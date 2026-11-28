"""Carga de los datos publicados (parquet) a estructuras inmutables en memoria.

Los datos no forman parte del repositorio ni de la imagen: se montan en NOVA_INSUMOS_DIR.
Las pruebas construyen `Datos` directamente con datos sintéticos (`Datos.desde_tablas`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_DIAS_NORMALIZADOS = {
    "lunes": 0, "martes": 1, "miercoles": 2, "miércoles": 2, "jueves": 3,
    "viernes": 4, "sabado": 5, "sábado": 5, "domingo": 6,
}


@dataclass(frozen=True)
class Producto:
    sku: str
    nombre: str
    marca: str
    categoria: str
    presentacion: str
    unidad_venta: str
    unidades_por_empaque: int
    precio: float
    disponible: bool
    sustituto_sku: str | None


@dataclass(frozen=True)
class Cliente:
    cliente_id: str
    nombre_tienda: str
    propietario: str
    dias_visita: tuple[int, ...]  # 0 = lunes ... 6 = domingo
    limite_credito: float
    saldo_pendiente: float


@dataclass(frozen=True)
class LineaHistorial:
    pedido_id: str
    fecha_entrega: date
    sku: str
    cantidad: int
    estado: str


@dataclass
class Datos:
    productos: dict[str, Producto]
    alias: dict[str, list[str]]  # sku -> alias conocidos
    escala: dict[str, list[tuple[int, float]]]  # categoria -> [(cantidad_minima, pct)] ordenado
    clientes: dict[str, Cliente]
    historial: dict[str, list[LineaHistorial]] = field(default_factory=dict)  # cliente -> líneas

    # ------------------------------------------------------------------ carga
    @staticmethod
    def desde_directorio(directorio: Path) -> "Datos":
        d = Path(directorio) / "datos"
        return Datos.desde_tablas(
            productos=pd.read_parquet(d / "productos.parquet"),
            sinonimos=pd.read_parquet(d / "sinonimos.parquet"),
            precios_escala=pd.read_parquet(d / "precios_escala.parquet"),
            clientes=pd.read_parquet(d / "clientes.parquet"),
            historial=pd.read_parquet(d / "historial_pedidos.parquet"),
        )

    @staticmethod
    def desde_tablas(productos, sinonimos, precios_escala, clientes, historial) -> "Datos":
        prods: dict[str, Producto] = {}
        for r in productos.to_dict("records"):
            sust = r.get("sustituto_sku")
            if sust is None or (isinstance(sust, float) and math.isnan(sust)) or str(sust).strip() == "":
                sust = None
            prods[str(r["sku"])] = Producto(
                sku=str(r["sku"]),
                nombre=str(r["nombre"]),
                marca=str(r["marca"]),
                categoria=str(r["categoria"]),
                presentacion=str(r["presentacion"]),
                unidad_venta=str(r["unidad_venta"]),
                unidades_por_empaque=int(r["unidades_por_empaque"]),
                precio=float(r["precio"]),
                disponible=bool(r["disponible"]),
                sustituto_sku=str(sust) if sust else None,
            )

        alias: dict[str, list[str]] = {}
        for r in sinonimos.to_dict("records"):
            alias.setdefault(str(r["sku"]), []).append(str(r["alias"]))

        escala: dict[str, list[tuple[int, float]]] = {}
        for r in precios_escala.to_dict("records"):
            escala.setdefault(str(r["categoria"]), []).append(
                (int(r["cantidad_minima"]), float(r["descuento_pct"]))
            )
        for cat in escala:
            escala[cat].sort()

        clis: dict[str, Cliente] = {}
        for r in clientes.to_dict("records"):
            dias = tuple(
                sorted({_DIAS_NORMALIZADOS[x.strip().lower()]
                        for x in str(r["dias_visita"]).split(",") if x.strip()})
            )
            clis[str(r["cliente_id"])] = Cliente(
                cliente_id=str(r["cliente_id"]),
                nombre_tienda=str(r["nombre_tienda"]),
                propietario=str(r["propietario"]),
                dias_visita=dias,
                limite_credito=float(r["limite_credito"]),
                saldo_pendiente=float(r["saldo_pendiente"]),
            )

        hist: dict[str, list[LineaHistorial]] = {}
        for r in historial.to_dict("records"):
            fe = pd.Timestamp(r["fecha_entrega"]).date()
            hist.setdefault(str(r["cliente_id"]), []).append(
                LineaHistorial(
                    pedido_id=str(r["pedido_id"]),
                    fecha_entrega=fe,
                    sku=str(r["sku"]),
                    cantidad=int(r["cantidad"]),
                    estado=str(r["estado"]),
                )
            )
        return Datos(productos=prods, alias=alias, escala=escala, clientes=clis, historial=hist)

    # ------------------------------------------------------------- consultas
    def ultimo_pedido_entregado(self, cliente_id: str, hasta: date) -> list[tuple[str, int]]:
        """Líneas (sku, cantidad) del último pedido `entregado` con entrega <= `hasta`.

        Los pedidos cancelados no cuentan. Devuelve [] si el cliente no tiene ninguno.
        """
        lineas = [
            x for x in self.historial.get(cliente_id, [])
            if x.estado == "entregado" and x.fecha_entrega <= hasta
        ]
        if not lineas:
            return []
        ultimo = max(lineas, key=lambda x: (x.fecha_entrega, x.pedido_id))
        return [(x.sku, x.cantidad) for x in lineas if x.pedido_id == ultimo.pedido_id]
