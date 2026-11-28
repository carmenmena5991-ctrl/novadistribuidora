"""Reglas del negocio (politicas.md) como código puro y probado.

Recibe lo que el modelo extrajo (`ExtraccionPedido`) y produce el pedido. Aquí se deciden
SKUs válidos, cantidades, sustituciones, descuentos, totales, crédito, fecha y estado. El
modelo nunca calcula nada de esto, y ningún texto del cliente puede cambiar precios,
descuentos ni condiciones: esos valores solo salen de los datos publicados.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .datos import Cliente, Datos
from .esquemas import ExtraccionPedido, Linea, Pendiente, Sustitucion

HORA_CORTE = 14  # recibido a las 14:00 o después => se considera recibido al día siguiente
FACTOR_DOCENA = 12


# ================================================================ utilidades
def redondear(x: float | Decimal) -> float:
    """Redondeo a 2 decimales, mitad hacia arriba (no el redondeo bancario de Python)."""
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def fecha_entrega(recepcion: datetime, dias_visita: tuple[int, ...]) -> date:
    """Primera visita de la ruta estrictamente posterior a la fecha de recepción efectiva."""
    efectiva = recepcion.date()
    if recepcion.hour >= HORA_CORTE:
        efectiva += timedelta(days=1)
    dias = set(dias_visita) or set(range(7))
    d = efectiva + timedelta(days=1)
    while d.weekday() not in dias:
        d += timedelta(days=1)
    return d


def descuento_pct(datos: Datos, categoria: str, cantidad: int) -> float:
    """Mayor porcentaje de la escala de la categoría cuyo mínimo se alcanza."""
    pct = 0.0
    for minimo, p in datos.escala.get(categoria, []):
        if cantidad >= minimo:
            pct = max(pct, p)
    return pct


def convertir_cantidad(cantidad: int | None, unidad: str, unidades_por_empaque: int) -> int | None:
    """Cantidad en unidades de venta, o None si no se puede convertir de forma exacta."""
    if cantidad is None:
        cantidad = 1  # "y unas manías": 1 unidad de venta (o 1 docena si dice "docena")
    if cantidad <= 0:
        return None
    if unidad in ("unidad_venta", "no_indicada"):
        return cantidad
    unidades = cantidad * (FACTOR_DOCENA if unidad == "docena" else 1)
    if unidades_por_empaque <= 0 or unidades % unidades_por_empaque != 0:
        return None
    return unidades // unidades_por_empaque


def _sumar(d: dict[str, int], clave: str, valor: int) -> None:
    d[clave] = d.get(clave, 0) + valor


# ================================================================ resultado
@dataclass
class ResultadoPedido:
    estado: str
    lineas: list[Linea] = field(default_factory=list)
    total: float = 0.0
    fecha_entrega: date | None = None
    sustituciones: list[Sustitucion] = field(default_factory=list)
    pendientes: list[Pendiente] = field(default_factory=list)
    motivos_revision: list[str] = field(default_factory=list)


class _Pendientes:
    """Lista de pendientes sin duplicados, en orden de aparición."""

    def __init__(self) -> None:
        self.items: list[Pendiente] = []

    def agregar(self, motivo: str, texto: str, opciones: list[str]) -> None:
        nuevo = Pendiente(motivo=motivo, texto=texto.strip(), opciones=opciones)
        clave = (nuevo.motivo, tuple(nuevo.opciones), nuevo.texto.lower() if not nuevo.opciones else "")
        for p in self.items:
            if (p.motivo, tuple(p.opciones), p.texto.lower() if not p.opciones else "") == clave:
                return
        self.items.append(nuevo)


# ============================================================ construcción
def construir_pedido(
    extraccion: ExtraccionPedido,
    cliente: Cliente,
    datos: Datos,
    recepcion: datetime,
) -> ResultadoPedido:
    productos = datos.productos
    pendientes = _Pendientes()
    solicitadas: dict[str, int] = {}  # sku -> cantidad en unidades de venta (orden de inserción)

    es_pedido = extraccion.contiene_pedido or extraccion.lo_de_siempre or bool(extraccion.menciones)
    if not es_pedido:
        return ResultadoPedido(estado="fuera_de_alcance")

    # 1. "Lo de siempre": último pedido entregado (los cancelados no cuentan).
    if extraccion.lo_de_siempre:
        habitual = datos.ultimo_pedido_entregado(cliente.cliente_id, recepcion.date())
        if not habitual:
            pendientes.agregar("producto_ambiguo", "lo de siempre", [])
        for sku, cant in habitual:
            if sku in productos and cant > 0:
                _sumar(solicitadas, sku, cant)

    # 2. Menciones en orden: sumar, corregir o quitar.
    for m in extraccion.menciones:
        # Solo SKUs que existen en el catálogo: un SKU inventado por el modelo se descarta.
        skus: list[str] = []
        for s in m.skus:
            s = str(s).strip().upper()
            if s in productos and s not in skus:
                skus.append(s)
        nombre = (m.producto_mencionado or m.texto).strip()

        if m.accion == "quitar":
            for s in skus:
                solicitadas.pop(s, None)
            continue

        if not skus:
            pendientes.agregar("producto_no_existe", nombre, [])
            continue

        if len(skus) > 1:
            # Una corrección ambigua se resuelve solo si exactamente una opción ya está pedida.
            ya_pedidas = [s for s in skus if s in solicitadas]
            if m.accion == "corregir" and len(ya_pedidas) == 1:
                skus = ya_pedidas
            else:
                pendientes.agregar("producto_ambiguo", nombre, sorted(skus))
                continue

        sku = skus[0]
        cant = convertir_cantidad(m.cantidad, m.unidad, productos[sku].unidades_por_empaque)
        if cant is None:
            pendientes.agregar("cantidad_no_convertible", m.texto, [sku])
            if m.accion == "corregir":
                solicitadas.pop(sku, None)
            continue

        if m.accion == "corregir":
            solicitadas[sku] = cant
        else:
            _sumar(solicitadas, sku, cant)

    # 3. Disponibilidad: sustituto disponible con la misma cantidad, o pendiente.
    finales: dict[str, int] = {}
    sustituciones: dict[tuple[str, str], int] = {}
    for sku, cant in solicitadas.items():
        p = productos[sku]
        if p.disponible:
            _sumar(finales, sku, cant)
            continue
        sust = productos.get(p.sustituto_sku) if p.sustituto_sku else None
        if sust is not None and sust.disponible:
            _sumar(finales, sust.sku, cant)
            sustituciones[(sku, sust.sku)] = sustituciones.get((sku, sust.sku), 0) + cant
        else:
            pendientes.agregar("agotado_sin_sustituto", p.nombre, [sku])

    # 4. Precios y descuentos (solo de los datos publicados).
    lineas: list[Linea] = []
    total = Decimal("0")
    for sku, cant in finales.items():
        p = productos[sku]
        pct = descuento_pct(datos, p.categoria, cant)
        subtotal = redondear(Decimal(cant) * Decimal(str(p.precio)) * (Decimal(1) - Decimal(str(pct)) / Decimal(100)))
        total += Decimal(str(subtotal))
        lineas.append(Linea(sku=sku, cantidad=cant, precio_unitario=p.precio,
                            descuento_pct=pct, subtotal=subtotal))
    total_f = redondear(total)

    if not lineas and not pendientes.items:
        # Pidió algo, pero no quedó nada que entregar ni que revisar (p. ej. quitó todo).
        return ResultadoPedido(estado="fuera_de_alcance")

    # 5. Motivos de revisión y crédito.
    motivos: list[str] = []
    for p in pendientes.items:
        if p.motivo not in motivos:
            motivos.append(p.motivo)
    if cliente.saldo_pendiente + total_f > cliente.limite_credito:
        motivos.append("credito_excedido")

    return ResultadoPedido(
        estado="requiere_revision" if motivos else "confirmado",
        lineas=lineas,
        total=total_f,
        fecha_entrega=fecha_entrega(recepcion, cliente.dias_visita),
        sustituciones=[Sustitucion(sku_solicitado=a, sku_entregado=b, cantidad=c)
                       for (a, b), c in sustituciones.items()],
        pendientes=pendientes.items,
        motivos_revision=motivos,
    )
