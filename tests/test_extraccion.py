"""El respaldo de modelo y los reintentos, con cadenas falsas (sin red ni modelo)."""

import pytest

from novadistribuidora.esquemas import ExtraccionPedido
from novadistribuidora.extraccion import ErrorExtraccion, ExtractorLLM, tabla_catalogo

OK = ExtraccionPedido(contiene_pedido=False, lo_de_siempre=False, menciones=[])


class Cadena:
    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = 0

    def invoke(self, entrada):
        self.llamadas += 1
        r = self.respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return {"raw": None, "parsed": r, "parsing_error": None}


def extractor(datos, principal, respaldo=None, reintentos=1):
    ex = ExtractorLLM(datos, "principal", "clave-falsa", reintentos=reintentos, modelo_respaldo="respaldo")
    ex._cadenas = [("principal", principal)] + ([("respaldo", respaldo)] if respaldo else [])
    return ex


def test_usa_principal_si_responde(datos):
    e, uso = extractor(datos, Cadena(OK), Cadena(OK)).extraer(["hola"])
    assert uso.modelo == "principal" and uso.llamadas == 1


def test_reintenta_y_luego_usa_respaldo(datos):
    p, r = Cadena(RuntimeError("timeout"), RuntimeError("timeout")), Cadena(OK)
    e, uso = extractor(datos, p, r).extraer(["hola"])
    assert p.llamadas == 2 and uso.modelo == "respaldo" and uso.extra["respaldo"]


def test_limite_de_ritmo_pasa_directo_al_respaldo(datos):
    p = Cadena(RuntimeError("Rate limit exceeded: 20 requests per minute"), OK)
    e, uso = extractor(datos, p, Cadena(OK)).extraer(["hola"])
    assert p.llamadas == 1 and uso.modelo == "respaldo"


def test_salida_invalida_cuenta_como_falla(datos):
    e, uso = extractor(datos, Cadena(None, None), Cadena(OK)).extraer(["hola"])
    assert uso.modelo == "respaldo"


def test_si_todos_fallan_error_claro(datos):
    with pytest.raises(ErrorExtraccion):
        extractor(datos, Cadena(RuntimeError("x"), RuntimeError("x")), Cadena(RuntimeError("y"))).extraer(["hola"])


def test_catalogo_del_prompt_no_incluye_precios(datos):
    t = tabla_catalogo(datos)
    assert "120" not in t and "precio" not in t.lower()


class Colgada:
    def invoke(self, entrada):
        import time
        time.sleep(3)


def test_llamada_colgada_se_corta_y_usa_respaldo(datos):
    import time
    ex = extractor(datos, Colgada(), Cadena(OK), reintentos=0)
    ex.limite_duro_s = 0.3
    t = time.perf_counter()
    e, uso = ex.extraer(["hola"])
    assert uso.modelo == "respaldo"
    assert time.perf_counter() - t < 2
