"""Confirmación al cliente, redactada con plantilla a partir del pedido ya calculado.

Se genera con código (no con el modelo) para que sea siempre coherente con el pedido: no
puede prometer productos agotados o pendientes ni mencionar precios distintos.
"""

from __future__ import annotations

from datetime import date, datetime

from .datos import DIAS_SEMANA, Datos
from .reglas import ResultadoPedido

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]
_PLURAL = {"fardo": "fardos", "caja": "cajas", "display": "displays", "quintal": "quintales"}


def saludo(recepcion: datetime) -> str:
    if recepcion.hour < 12:
        return "¡Buenos días!"
    if recepcion.hour < 19:
        return "¡Buenas tardes!"
    return "¡Buenas noches!"


def fecha_larga(d: date) -> str:
    return f"{DIAS_SEMANA[d.weekday()]} {d.day} de {MESES[d.month - 1]}"


def _cantidad(cant: int, unidad: str) -> str:
    return f"{cant} {unidad if cant == 1 else _PLURAL.get(unidad, unidad + 's')}"


def _enumerar(partes: list[str]) -> str:
    if len(partes) <= 1:
        return "".join(partes)
    return ", ".join(partes[:-1]) + " y " + partes[-1]


def redactar(resultado: ResultadoPedido, datos: Datos, recepcion: datetime) -> str:
    s = saludo(recepcion)
    if resultado.estado == "fuera_de_alcance":
        return (f"{s} Gracias por escribirnos. Por este medio tomamos pedidos; "
                "un asesor le responderá su consulta a la brevedad.")

    prods = datos.productos
    partes: list[str] = [s]
    if resultado.lineas:
        items = [f"{_cantidad(l.cantidad, prods[l.sku].unidad_venta)} de {prods[l.sku].nombre}"
                 for l in resultado.lineas]
        partes.append(f"Recibimos su pedido: {_enumerar(items)}, por un total de Q{resultado.total:,.2f}.")
    else:
        partes.append("Recibimos su mensaje.")

    for sub in resultado.sustituciones:
        partes.append(f"{prods[sub.sku_solicitado].nombre} está agotado; en su lugar le enviamos "
                      f"{prods[sub.sku_entregado].nombre}.")

    if resultado.pendientes:
        textos = _enumerar([f"«{p.texto}»" for p in resultado.pendientes])
        partes.append(f"Sobre {textos}, un asesor le confirmará.")
    if "credito_excedido" in resultado.motivos_revision:
        partes.append("Un asesor revisará su crédito antes de despachar el pedido.")

    if resultado.fecha_entrega is not None:
        if resultado.estado == "confirmado":
            partes.append(f"Entrega el {fecha_larga(resultado.fecha_entrega)}.")
        else:
            partes.append(f"Una vez confirmado, se entregaría el {fecha_larga(resultado.fecha_entrega)}.")
    partes.append("¡Gracias!")
    return " ".join(partes)
