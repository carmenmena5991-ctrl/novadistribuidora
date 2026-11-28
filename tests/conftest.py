"""Datos sintéticos y un extractor falso: las pruebas no usan el modelo, MLflow ni los datos publicados."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from novadistribuidora.datos import Datos
from novadistribuidora.esquemas import ExtraccionPedido, Mencion
from novadistribuidora.extraccion import Uso


def _productos() -> pd.DataFrame:
    filas = [
        # sku, nombre, categoria, unidad, upe, precio, disponible, sustituto
        ("B01", "Kola 600 ml", "bebidas", "fardo", 24, 120.0, True, None),
        ("B02", "Kola 1.5 L", "bebidas", "fardo", 12, 144.0, True, None),
        ("B03", "Kola 3 L", "bebidas", "fardo", 6, 132.0, False, "B02"),
        ("B11", "Energía 473 ml", "bebidas", "fardo", 12, 150.0, True, None),
        ("A06", "Aceite Dorado 750 ml", "abarrotes", "caja", 12, 228.0, True, None),
        ("A07", "Aceite Palma 750 ml", "abarrotes", "caja", 12, 192.0, False, "A06"),
        ("A13", "Café Instantáneo 50 g", "abarrotes", "caja", 24, 360.0, False, None),
        ("A15", "Sopa Pollo 64 g", "abarrotes", "caja", 24, 120.0, True, None),
        ("A02", "Arroz quintal", "abarrotes", "quintal", 1, 480.0, True, None),
        ("L03", "Cloro 1 L", "limpieza", "caja", 12, 108.0, True, None),
        ("X01", "Agotado con sustituto agotado", "snacks", "display", 10, 10.0, False, "A13"),
    ]
    return pd.DataFrame([
        {"sku": s, "nombre": n, "marca": n.split()[0], "categoria": c, "presentacion": "-",
         "unidad_venta": u, "unidades_por_empaque": e, "precio": p, "disponible": d, "sustituto_sku": st}
        for s, n, c, u, e, p, d, st in filas
    ])


@pytest.fixture
def datos() -> Datos:
    return Datos.desde_tablas(
        productos=_productos(),
        sinonimos=pd.DataFrame([{"sku": "B01", "alias": "kola 600"}]),
        precios_escala=pd.DataFrame([
            {"categoria": "bebidas", "cantidad_minima": 10, "descuento_pct": 3},
            {"categoria": "bebidas", "cantidad_minima": 20, "descuento_pct": 5},
            {"categoria": "abarrotes", "cantidad_minima": 5, "descuento_pct": 2},
            {"categoria": "abarrotes", "cantidad_minima": 10, "descuento_pct": 4},
        ]),
        clientes=pd.DataFrame([
            {"cliente_id": "C001", "nombre_tienda": "T1", "propietario": "P1", "municipio": "M",
             "dias_visita": "lunes,jueves", "limite_credito": 8000, "saldo_pendiente": 1200},
            {"cliente_id": "C002", "nombre_tienda": "T2", "propietario": "P2", "municipio": "M",
             "dias_visita": "sábado", "limite_credito": 1000, "saldo_pendiente": 900},
        ]),
        historial=pd.DataFrame([
            {"pedido_id": "P1", "cliente_id": "C001", "fecha_entrega": pd.Timestamp("2026-11-02"), "sku": "B01", "cantidad": 9, "estado": "entregado"},
            {"pedido_id": "P2", "cliente_id": "C001", "fecha_entrega": pd.Timestamp("2026-11-09"), "sku": "B01", "cantidad": 2, "estado": "entregado"},
            {"pedido_id": "P2", "cliente_id": "C001", "fecha_entrega": pd.Timestamp("2026-11-09"), "sku": "B03", "cantidad": 1, "estado": "entregado"},
            {"pedido_id": "P2", "cliente_id": "C001", "fecha_entrega": pd.Timestamp("2026-11-09"), "sku": "A13", "cantidad": 3, "estado": "entregado"},
            {"pedido_id": "P3", "cliente_id": "C001", "fecha_entrega": pd.Timestamp("2026-11-12"), "sku": "L03", "cantidad": 7, "estado": "cancelado"},
        ]),
    )


def m(skus, cantidad=None, unidad="no_indicada", accion="agregar", texto=None, nombre=None) -> Mencion:
    if isinstance(skus, str):
        skus = [skus]
    t = texto or f"{cantidad} de {'/'.join(skus) or 'algo'}"
    return Mencion(texto=t, producto_mencionado=nombre or t, accion=accion, skus=skus,
                   cantidad=cantidad, unidad=unidad)


def extr(*menciones, siempre=False, pedido=True) -> ExtraccionPedido:
    return ExtraccionPedido(contiene_pedido=pedido, lo_de_siempre=siempre, menciones=list(menciones))


LUNES_10AM = datetime(2026, 11, 23, 10, 0)  # lunes 23-nov-2026


class ExtractorFalso:
    """Devuelve una extracción fija; registra los mensajes que recibió."""

    def __init__(self, extraccion: ExtraccionPedido | Exception) -> None:
        self.extraccion = extraccion
        self.recibidos: list[list[str]] = []

    def extraer(self, mensajes):
        self.recibidos.append(mensajes)
        if isinstance(self.extraccion, Exception):
            raise self.extraccion
        return self.extraccion, Uso(tokens_entrada=10, tokens_salida=5, llamadas=1, modelo="falso")
