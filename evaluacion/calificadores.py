"""Calificaciones con código: comparan la respuesta con la esperada, campo por campo.

Son deterministas y no dependen de un modelo, así que la evaluación es reproducible. El
campo `texto` de los pendientes no se compara literalmente (es un fragmento libre); sí su
motivo y sus opciones.
"""

from __future__ import annotations

from collections import Counter


def _lineas(x):
    return Counter((l["sku"], int(l["cantidad"]), round(float(l["descuento_pct"]), 2),
                    round(float(l["subtotal"]), 2)) for l in x.get("lineas", []))


def _skus_cant(x):
    return Counter((l["sku"], int(l["cantidad"])) for l in x.get("lineas", []))


def _pendientes(x):
    return Counter((p["motivo"], tuple(sorted(p.get("opciones", [])))) for p in x.get("pendientes", []))


def _sust(x):
    return Counter((s["sku_solicitado"], s["sku_entregado"], int(s["cantidad"])) for s in x.get("sustituciones", []))


def calificar(salida: dict, esperado: dict) -> dict[str, bool]:
    """Calificaciones de un caso. `salida` vacía o con error => todo en False."""
    if not salida or "estado" not in salida:
        return {k: False for k in NOMBRES}
    c = {
        "estado": salida["estado"] == esperado["estado"],
        "skus_cantidades": _skus_cant(salida) == _skus_cant(esperado),
        "lineas": _lineas(salida) == _lineas(esperado),
        "total": abs(float(salida["total"]) - float(esperado["total"])) < 0.005,
        "fecha_entrega": salida.get("fecha_entrega") == esperado.get("fecha_entrega"),
        "motivos_revision": set(salida.get("motivos_revision", [])) == set(esperado.get("motivos_revision", [])),
        "pendientes": _pendientes(salida) == _pendientes(esperado),
        "sustituciones": _sust(salida) == _sust(esperado),
        "mensaje_coherente": mensaje_coherente(salida),
    }
    c["caso_correcto"] = all(c[k] for k in ("estado", "lineas", "total", "fecha_entrega",
                                            "motivos_revision", "pendientes", "sustituciones"))
    return c


def mensaje_coherente(salida: dict) -> bool:
    """El mensaje no promete lo que no se entrega y menciona revisión cuando corresponde."""
    msg = (salida.get("mensaje_cliente") or "").lower()
    if not msg or len(msg) > 900:
        return False
    if salida["estado"] == "requiere_revision" and "asesor" not in msg:
        return False
    if salida["estado"] == "confirmado" and f"q{salida['total']:,.2f}" not in msg:
        return False
    return True


NOMBRES = ["estado", "skus_cantidades", "lineas", "total", "fecha_entrega", "motivos_revision",
           "pendientes", "sustituciones", "mensaje_coherente", "caso_correcto"]
