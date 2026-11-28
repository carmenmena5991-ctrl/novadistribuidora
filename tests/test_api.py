import pytest
from fastapi.testclient import TestClient

from conftest import ExtractorFalso, extr, m
from novadistribuidora.api import Estado, crear_app
from novadistribuidora.extraccion import ErrorExtraccion
from novadistribuidora.observabilidad import Observabilidad
from novadistribuidora.servicio import ServicioPedidos

VALIDA = {"cliente_id": "C001", "fecha_hora": "2026-11-23T15:20",
          "mensajes": ["Buenas, mándeme 2 fardos de kola 600, una caja de aceite", "y 48 latas de energía max"]}


def cliente_http(datos, extraccion, mlflow_uri=None):
    est = Estado()
    est.obs = Observabilidad(mlflow_uri, "pruebas")  # sin iniciar: no hay hilo ni llamadas
    est.servicio = ServicioPedidos(datos, ExtractorFalso(extraccion))
    est.modelo = "falso"
    return TestClient(crear_app(est))


@pytest.fixture
def anexo():
    return extr(m("B01", 2, "unidad_venta"), m(["A06", "A07"], 1, "unidad_venta", nombre="aceite"),
                m("B11", 48, "unidad_suelta"))


def test_contrato_respuesta(datos, anexo):
    r = cliente_http(datos, anexo).post("/v1/pedidos/interpretar", json=VALIDA)
    assert r.status_code == 200
    b = r.json()
    assert set(b) == {"cliente_id", "estado", "lineas", "total", "fecha_entrega", "sustituciones",
                      "pendientes", "motivos_revision", "mensaje_cliente"}
    assert b["estado"] == "requiere_revision"
    assert b["lineas"] == [
        {"sku": "B01", "cantidad": 2, "precio_unitario": 120.0, "descuento_pct": 0, "subtotal": 240.0},
        {"sku": "B11", "cantidad": 4, "precio_unitario": 150.0, "descuento_pct": 0, "subtotal": 600.0},
    ]
    assert b["total"] == 840.0
    assert b["fecha_entrega"] == "2026-11-26"
    assert b["pendientes"] == [{"motivo": "producto_ambiguo", "texto": "aceite", "opciones": ["A06", "A07"]}]
    assert b["motivos_revision"] == ["producto_ambiguo"]
    assert "jueves 26 de noviembre" in b["mensaje_cliente"]
    assert "asesor" in b["mensaje_cliente"]


def test_fuera_de_alcance_contrato(datos):
    b = cliente_http(datos, extr(pedido=False)).post("/v1/pedidos/interpretar", json=VALIDA).json()
    assert (b["estado"], b["lineas"], b["total"], b["fecha_entrega"]) == ("fuera_de_alcance", [], 0, None)


def test_cliente_inexistente_404(datos, anexo):
    r = cliente_http(datos, anexo).post("/v1/pedidos/interpretar", json={**VALIDA, "cliente_id": "C999"})
    assert r.status_code == 404
    assert "C999" in r.json()["mensaje"]


@pytest.mark.parametrize("cuerpo, campo", [
    ({"fecha_hora": "2026-11-23T15:20", "mensajes": ["hola"]}, "cliente_id"),
    ({"cliente_id": "C001", "mensajes": ["hola"]}, "fecha_hora"),
    ({"cliente_id": "C001", "fecha_hora": "2026-11-23T15:20"}, "mensajes"),
    ({"cliente_id": "C001", "fecha_hora": "2026-11-23T15:20", "mensajes": []}, "mensajes"),
    ({"cliente_id": "C001", "fecha_hora": "2026-11-23T15:20", "mensajes": ["  "]}, "mensajes"),
    ({"cliente_id": "C001", "fecha_hora": "23/11/2026 15:20", "mensajes": ["hola"]}, "fecha_hora"),
    ({"cliente_id": "C001", "fecha_hora": "2026-13-40T15:20", "mensajes": ["hola"]}, "fecha_hora"),
    ({"cliente_id": "C001", "fecha_hora": "2026-11-23", "mensajes": ["hola"]}, "fecha_hora"),
    ({"cliente_id": "C001", "fecha_hora": "2026-11-23T15:20:00", "mensajes": ["hola"]}, "fecha_hora"),
    ({"cliente_id": "C001", "fecha_hora": "2026-11-23T15:20", "mensajes": "hola"}, "mensajes"),
    ({"cliente_id": "", "fecha_hora": "2026-11-23T15:20", "mensajes": ["hola"]}, "cliente_id"),
    ({"cliente_id": 5, "fecha_hora": "2026-11-23T15:20", "mensajes": ["hola"]}, "cliente_id"),
])
def test_solicitud_invalida_422(datos, anexo, cuerpo, campo):
    cli = cliente_http(datos, anexo)
    r = cli.post("/v1/pedidos/interpretar", json=cuerpo)
    assert r.status_code == 422
    assert campo in r.json()["mensaje"]


def test_json_mal_formado_422(datos, anexo):
    r = cliente_http(datos, anexo).post("/v1/pedidos/interpretar", content=b"{no es json",
                                        headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert r.json()["mensaje"].endswith("cuerpo: el cuerpo no es un JSON válido")


def test_invalida_no_llama_al_modelo(datos, anexo):
    est_cli = cliente_http(datos, anexo)
    est_cli.post("/v1/pedidos/interpretar", json={**VALIDA, "mensajes": []})
    assert est_cli.app.state.nova.servicio.extractor.recibidos == []


def test_modelo_caido_503(datos):
    r = cliente_http(datos, ErrorExtraccion("timeout")).post("/v1/pedidos/interpretar", json=VALIDA)
    assert r.status_code == 503


def test_health_degradado_sin_mlflow(datos, anexo):
    # Puerto cerrado: MLflow "caído". La API responde y lo reporta.
    cli = cliente_http(datos, anexo, mlflow_uri="http://127.0.0.1:9")
    r = cli.get("/health")
    assert r.status_code == 200
    b = r.json()
    assert b["estado"] == "degradado"
    assert "MLflow" in b["motivo"]
    # y la API sigue interpretando pedidos
    assert cli.post("/v1/pedidos/interpretar", json=VALIDA).status_code == 200


def test_health_sin_datos(datos):
    est = Estado()
    est.error_arranque = "no se pudieron cargar los datos"
    cli = TestClient(crear_app(est))
    b = cli.get("/health").json()
    assert b["estado"] == "degradado"
    assert cli.post("/v1/pedidos/interpretar", json=VALIDA).status_code == 503
