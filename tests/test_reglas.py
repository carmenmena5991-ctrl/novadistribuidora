from datetime import date, datetime

import pytest

from conftest import LUNES_10AM, extr, m
from novadistribuidora.reglas import (construir_pedido, convertir_cantidad, descuento_pct,
                                      fecha_entrega, redondear)


def pedido(datos, e, cliente="C001", cuando=LUNES_10AM):
    return construir_pedido(e, datos.clientes[cliente], datos, cuando)


def lineas(res):
    return [(l.sku, l.cantidad) for l in res.lineas]


# ------------------------------------------------------------------ fechas
@pytest.mark.parametrize("recepcion, esperado", [
    (datetime(2026, 11, 23, 15, 20), date(2026, 11, 26)),  # ejemplo del Anexo (lun 15:20 -> jue)
    (datetime(2026, 11, 23, 13, 59), date(2026, 11, 26)),  # lunes antes del corte -> jueves
    (datetime(2026, 11, 22, 13, 0), date(2026, 11, 23)),   # domingo -> lunes
    (datetime(2026, 11, 22, 14, 0), date(2026, 11, 26)),   # domingo 14:00 = lunes -> jueves
    (datetime(2026, 11, 25, 23, 59), date(2026, 11, 30)),  # miércoles noche = jueves -> lunes
])
def test_fecha_entrega(recepcion, esperado):
    assert fecha_entrega(recepcion, (0, 3)) == esperado


def test_fecha_entrega_visita_unica_semanal():
    # sábado 28-nov a las 14:53 => domingo 29 => próximo sábado 5-dic
    assert fecha_entrega(datetime(2026, 11, 28, 14, 53), (5,)) == date(2026, 12, 5)


# ---------------------------------------------------------------- cálculos
def test_redondeo_mitad_hacia_arriba():
    assert redondear(0.125) == 0.13
    assert redondear(2.675) == 2.68  # con float y round() daría 2.67


@pytest.mark.parametrize("cant, unidad, upe, esperado", [
    (48, "unidad_suelta", 12, 4),
    (36, "unidad_suelta", 24, None),
    (1, "docena", 12, 1),
    (1, "docena", 24, None),
    (3, "unidad_venta", 24, 3),
    (None, "no_indicada", 24, 1),
    (0, "unidad_venta", 24, None),
    (-2, "no_indicada", 24, None),
])
def test_convertir_cantidad(cant, unidad, upe, esperado):
    assert convertir_cantidad(cant, unidad, upe) == esperado


def test_descuento_mayor_que_se_alcanza(datos):
    assert descuento_pct(datos, "bebidas", 9) == 0
    assert descuento_pct(datos, "bebidas", 10) == 3
    assert descuento_pct(datos, "bebidas", 25) == 5
    assert descuento_pct(datos, "limpieza", 100) == 0  # categoría sin escala


# ---------------------------------------------------------------- pedidos
def test_ejemplo_del_anexo(datos):
    e = extr(m("B01", 2, "unidad_venta"), m(["A06", "A07"], 1, "unidad_venta", nombre="aceite"),
             m("B11", 48, "unidad_suelta"))
    r = pedido(datos, e, cuando=datetime(2026, 11, 23, 15, 20))
    assert r.estado == "requiere_revision"
    assert lineas(r) == [("B01", 2), ("B11", 4)]
    assert r.total == 840.0
    assert r.fecha_entrega == date(2026, 11, 26)
    assert [(p.motivo, p.texto, p.opciones) for p in r.pendientes] == [("producto_ambiguo", "aceite", ["A06", "A07"])]
    assert r.motivos_revision == ["producto_ambiguo"]


def test_descuento_y_subtotal(datos):
    r = pedido(datos, extr(m("B01", 20, "unidad_venta")))
    l = r.lineas[0]
    assert (l.descuento_pct, l.subtotal) == (5, 2280.0)
    assert r.estado == "confirmado"


def test_cantidades_se_suman_y_correccion_reemplaza(datos):
    r = pedido(datos, extr(m("B01", 2), m("B01", 3)))
    assert lineas(r) == [("B01", 5)]
    r = pedido(datos, extr(m("B01", 3), m("B02", 1), m("B01", 5, accion="corregir")))
    assert lineas(r) == [("B01", 5), ("B02", 1)]


def test_quitar_linea(datos):
    r = pedido(datos, extr(m("B01", 2), m("B02", 1), m("B02", accion="quitar")))
    assert lineas(r) == [("B01", 2)]


def test_sin_cantidad_es_una_unidad_de_venta(datos):
    assert lineas(pedido(datos, extr(m("A15")))) == [("A15", 1)]


def test_cantidad_no_convertible(datos):
    r = pedido(datos, extr(m("B01", 36, "unidad_suelta", texto="36 botellas de kola")))
    assert r.estado == "requiere_revision"
    assert r.lineas == []
    assert r.pendientes[0].motivo == "cantidad_no_convertible"
    assert r.pendientes[0].opciones == ["B01"]


def test_producto_no_existe_y_sku_inventado(datos):
    r = pedido(datos, extr(m([], 2, nombre="cerveza"), m(["Z99"], 1, nombre="cigarros"), m("A15", 1)))
    assert [p.motivo for p in r.pendientes] == ["producto_no_existe", "producto_no_existe"]
    assert lineas(r) == [("A15", 1)]
    assert r.motivos_revision == ["producto_no_existe"]


def test_agotado_con_sustituto(datos):
    r = pedido(datos, extr(m("B03", 2), m("B02", 1)))
    assert lineas(r) == [("B02", 3)]  # el sustituto se suma a la línea existente
    assert [(s.sku_solicitado, s.sku_entregado, s.cantidad) for s in r.sustituciones] == [("B03", "B02", 2)]
    assert r.estado == "confirmado"


def test_agotado_sin_sustituto_o_sustituto_agotado(datos):
    r = pedido(datos, extr(m("A13", 1), m("X01", 1), m("A15", 1)))
    assert [(p.motivo, p.texto, p.opciones) for p in r.pendientes] == [
        ("agotado_sin_sustituto", "Café Instantáneo 50 g", ["A13"]),
        ("agotado_sin_sustituto", "Agotado con sustituto agotado", ["X01"]),
    ]
    assert lineas(r) == [("A15", 1)]


def test_lo_de_siempre_usa_ultimo_entregado(datos):
    # P3 está cancelado: vale P2 (B01 x2, B03 x1 -> B02, A13 agotado sin sustituto)
    r = pedido(datos, extr(m("A15", 1), siempre=True))
    assert lineas(r) == [("B01", 2), ("B02", 1), ("A15", 1)]
    assert r.sustituciones[0].sku_solicitado == "B03"
    assert r.motivos_revision == ["agotado_sin_sustituto"]


def test_lo_de_siempre_con_exclusion(datos):
    r = pedido(datos, extr(m("A13", accion="quitar"), siempre=True))
    assert r.estado == "confirmado"
    assert lineas(r) == [("B01", 2), ("B02", 1)]


def test_lo_de_siempre_sin_historial_va_a_revision(datos):
    r = pedido(datos, extr(siempre=True), cliente="C002")
    assert r.estado == "requiere_revision"
    assert r.pendientes[0].motivo == "producto_ambiguo"


def test_credito_excedido(datos):
    r = pedido(datos, extr(m("A15", 1)), cliente="C002")  # 900 + 120 > 1000
    assert r.estado == "requiere_revision"
    assert r.motivos_revision == ["credito_excedido"]
    assert lineas(r) == [("A15", 1)]
    assert all(p.motivo != "credito_excedido" for p in r.pendientes)


def test_credito_se_evalua_con_saldo_mas_total(datos):
    r = pedido(datos, extr(m("L03", 1)), cliente="C002")  # 900 + 108 > 1000 -> excede
    assert "credito_excedido" in r.motivos_revision
    r = pedido(datos, extr(m("B01", 0, "unidad_suelta")), cliente="C002")
    assert "credito_excedido" not in r.motivos_revision


def test_fuera_de_alcance(datos):
    r = pedido(datos, extr(pedido=False))
    assert (r.estado, r.lineas, r.total, r.fecha_entrega) == ("fuera_de_alcance", [], 0.0, None)


def test_correccion_ambigua_se_resuelve_con_lo_ya_pedido(datos):
    r = pedido(datos, extr(m("B01", 3), m(["B01", "B02"], 5, accion="corregir")))
    assert lineas(r) == [("B01", 5)]
    assert r.pendientes == []


def test_pendientes_duplicados_se_registran_una_vez(datos):
    r = pedido(datos, extr(m(["A06", "A07"], 1, nombre="aceite"), m(["A06", "A07"], 2, nombre="aceite")))
    assert len(r.pendientes) == 1


@pytest.mark.parametrize("dicho, esperado", [
    ("quintal", "unidad_venta"), ("farditos", "unidad_venta"), ("cajas", "unidad_venta"),
    ("latas", "unidad_suelta"), ("botellas", "unidad_suelta"), ("docenas", "docena"),
    ("unidad_suelta", "unidad_suelta"), ("algo raro", "no_indicada"), (None, "no_indicada"),
])
def test_unidad_del_modelo_se_normaliza(dicho, esperado):
    from novadistribuidora.esquemas import Mencion
    m = Mencion(texto="x", producto_mencionado="x", accion="agregar", skus=["B01"], cantidad=1, unidad=dicho)
    assert m.unidad == esperado
