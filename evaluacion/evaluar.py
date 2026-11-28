"""Evaluación reproducible en MLflow y comparación de alternativas (modelo x prompt).

Ejecuta el mismo pipeline que la API (extracción LLM + reglas + mensaje) sobre los casos
publicados (insumos/ejemplos/mensajes_dev.jsonl) y los propios (evaluacion/casos_propios.jsonl),
con `mlflow.genai.evaluate` y calificaciones con código. Cada alternativa queda como un run
del experimento `novadistribuidora-evaluacion`, con trazas por caso. Escribe la comparación en
evidencia/.

Uso:
    python evaluacion/evaluar.py --alternativas openai/gpt-6-luna:v2 anthropic/claude-haiku-5.5:v2
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / ".env")
os.environ.setdefault("MLFLOW_TRACKING_URI", "http://localhost:5000")

import mlflow  # noqa: E402
from mlflow.genai.scorers import scorer  # noqa: E402

from evaluacion.calificadores import NOMBRES, calificar  # noqa: E402
from novadistribuidora.datos import Datos  # noqa: E402
from novadistribuidora.esquemas import SolicitudInterpretar  # noqa: E402
from novadistribuidora.extraccion import PROMPTS, ExtractorLLM  # noqa: E402
from novadistribuidora.servicio import ServicioPedidos  # noqa: E402

EXPERIMENTO = "novadistribuidora-evaluacion"


def cargar_casos(rutas: list[Path]) -> list[dict]:
    casos = []
    for ruta in rutas:
        origen = "propio" if "propios" in ruta.name else "publicado"
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            if linea.strip():
                c = json.loads(linea)
                c["origen"] = origen
                casos.append(c)
    return casos


def precios_openrouter() -> dict[str, tuple[float, float]]:
    """USD por token (entrada, salida) publicados por OpenRouter; respaldo si no viene el costo."""
    try:
        with urllib.request.urlopen("https://openrouter.ai/api/v1/models", timeout=20) as r:
            datos = json.load(r)["data"]
        return {m["id"]: (float(m["pricing"]["prompt"]), float(m["pricing"]["completion"])) for m in datos}
    except Exception:  # noqa: BLE001
        return {}


def percentil(xs: list[float], p: float) -> float:
    if not xs:
        return float("nan")
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    f, c = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


class Ritmo:
    """Limita las solicitudes por minuto (las cuentas nuevas de OpenRouter admiten 20/min por modelo)."""

    def __init__(self, rpm: float) -> None:
        self.intervalo = 60.0 / rpm if rpm > 0 else 0.0
        self.siguiente = 0.0
        self.lock = threading.Lock()

    def esperar(self) -> None:
        with self.lock:
            ahora = time.monotonic()
            turno = max(ahora, self.siguiente)
            self.siguiente = turno + self.intervalo
        time.sleep(max(0.0, turno - ahora))


def evaluar_alternativa(modelo: str, prompt: str, casos: list[dict], datos: Datos,
                        precios: dict, workers: int, rpm: float = 18) -> dict:
    extractor = ExtractorLLM(datos, modelo, os.environ["OPENROUTER_API_KEY"], prompt_version=prompt,
                             timeout_s=float(os.getenv("NOVA_LLM_TIMEOUT_S", "60")), reintentos=2,
                             modelo_respaldo=None)  # se evalúa cada modelo por sí solo
    servicio = ServicioPedidos(datos, extractor, trazado_activo=lambda: True)
    registro: dict[str, dict] = {}
    lock = threading.Lock()
    ritmo = Ritmo(rpm)

    def predict_fn(caso_id: str, cliente_id: str, fecha_hora: str, mensajes: list[str]) -> dict:
        sol = SolicitudInterpretar(cliente_id=cliente_id, fecha_hora=fecha_hora, mensajes=mensajes)
        ritmo.esperar()  # la espera por el límite de ritmo no cuenta en la latencia
        t0 = time.perf_counter()
        try:
            resp, uso, _ = servicio.interpretar(sol)
            salida = resp.model_dump()
            error = None
        except Exception as e:  # noqa: BLE001 - un caso fallido cuenta como incorrecto
            salida, uso, error = {}, None, f"{type(e).__name__}: {e}"
        lat = time.perf_counter() - t0
        costo = None
        if uso is not None:
            costo = uso.costo_usd
            if costo is None and modelo in precios:
                pi, po = precios[modelo]
                costo = uso.tokens_entrada * pi + uso.tokens_salida * po
        with lock:
            registro[caso_id] = {
                "salida": salida, "latencia_s": lat, "error": error,
                "tokens_entrada": uso.tokens_entrada if uso else 0,
                "tokens_salida": uso.tokens_salida if uso else 0,
                "llamadas_llm": uso.llamadas if uso else 0,
                "costo_usd": costo,
            }
        return salida

    def _hacer_scorer(nombre: str):
        @scorer(name=nombre)
        def _s(outputs, expectations) -> bool:
            return calificar(outputs or {}, expectations["respuesta_esperada"])[nombre]
        return _s

    scorers = [_hacer_scorer(n) for n in NOMBRES]
    data = [{
        "inputs": {"caso_id": c["id"], **c["entrada"]},
        "expectations": {"respuesta_esperada": c["esperado"]},  # MLflow no admite valores null sueltos
        "tags": {"tipo": c.get("tipo", ""), "origen": c["origen"]},
    } for c in casos]

    os.environ["MLFLOW_GENAI_EVAL_MAX_WORKERS"] = str(workers)
    nombre_run = f"{modelo} | prompt {prompt}"
    with mlflow.start_run(run_name=nombre_run) as run:
        mlflow.log_params({"modelo": modelo, "prompt": prompt, "casos": len(casos),
                           "arquitectura": "cadena: prompt | with_structured_output + reglas en código"})
        t0 = time.perf_counter()
        mlflow.genai.evaluate(data=data, predict_fn=predict_fn, scorers=scorers)
        duracion = time.perf_counter() - t0

        # Agregados propios (precisión por campo, latencia, tokens, costo).
        filas = []
        for c in casos:
            r = registro.get(c["id"], {"salida": {}, "latencia_s": float("nan"), "error": "sin ejecutar",
                                       "tokens_entrada": 0, "tokens_salida": 0, "costo_usd": None, "llamadas_llm": 0})
            cal = calificar(r["salida"], c["esperado"])
            filas.append({"id": c["id"], "tipo": c.get("tipo", ""), "origen": c["origen"], **cal,
                          "latencia_s": round(r["latencia_s"], 3), "tokens_entrada": r["tokens_entrada"],
                          "tokens_salida": r["tokens_salida"], "costo_usd": r["costo_usd"],
                          "error": r["error"], "estado_obtenido": r["salida"].get("estado"),
                          "estado_esperado": c["esperado"]["estado"]})
        lat = [f["latencia_s"] for f in filas if f["error"] is None]
        costos = [f["costo_usd"] for f in filas if f["costo_usd"] is not None]
        res = {
            "alternativa": nombre_run, "modelo": modelo, "prompt": prompt, "run_id": run.info.run_id,
            "casos": len(filas),
            **{f"acc_{n}": round(sum(f[n] for f in filas) / len(filas), 4) for n in NOMBRES},
            "acc_caso_publicados": _acc(filas, "publicado"),
            "acc_caso_propios": _acc(filas, "propio"),
            "errores": sum(1 for f in filas if f["error"]),
            "rpm_limite": rpm,
            "latencia_p50_s": round(percentil(lat, 0.5), 3),
            "latencia_p95_s": round(percentil(lat, 0.95), 3),
            "latencia_media_s": round(statistics.mean(lat), 3) if lat else None,
            "tokens_entrada_medio": round(statistics.mean(f["tokens_entrada"] for f in filas), 1),
            "tokens_salida_medio": round(statistics.mean(f["tokens_salida"] for f in filas), 1),
            "costo_por_pedido_usd": round(statistics.mean(costos), 6) if costos else None,
            "costo_1000_pedidos_usd": round(1000 * statistics.mean(costos), 3) if costos else None,
            "duracion_total_s": round(duracion, 1),
        }
        mlflow.log_metrics({k: v for k, v in res.items()
                            if isinstance(v, (int, float)) and v is not None and k not in ("casos",)})
        mlflow.log_table({k: [f[k] for f in filas] for k in filas[0]}, artifact_file="detalle_por_caso.json")
    return {"resumen": res, "filas": filas}


def _acc(filas, origen):
    sub = [f for f in filas if f["origen"] == origen]
    return round(sum(f["caso_correcto"] for f in sub) / len(sub), 4) if sub else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--alternativas", nargs="+", required=True, help="modelo:prompt, p. ej. openai/gpt-6-luna:v2")
    ap.add_argument("--insumos", default=os.getenv("NOVA_INSUMOS_DIR", str(RAIZ / "insumos")))
    ap.add_argument("--solo", choices=["publicados", "propios"], default=None)
    ap.add_argument("--limite", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--rpm", type=float, default=18, help="solicitudes por minuto al modelo (0 = sin límite)")
    ap.add_argument("--salida", default=str(RAIZ / "evidencia"))
    args = ap.parse_args()

    insumos = Path(args.insumos)
    rutas = []
    if args.solo != "propios":
        rutas.append(insumos / "ejemplos" / "mensajes_dev.jsonl")
    if args.solo != "publicados":
        rutas.append(RAIZ / "evaluacion" / "casos_propios.jsonl")
    casos = cargar_casos(rutas)[: args.limite]
    datos = Datos.desde_directorio(insumos)
    precios = precios_openrouter()

    mlflow.set_experiment(EXPERIMENTO)
    salida = Path(args.salida)
    salida.mkdir(parents=True, exist_ok=True)
    resumenes = []
    for alt in args.alternativas:
        modelo, _, prompt = alt.rpartition(":")
        if prompt not in PROMPTS:  # sin sufijo de prompt (los ids pueden tener ":", p. ej. ":free")
            modelo, prompt = alt, "v2"
        print(f"\n=== {modelo} (prompt {prompt}) · {len(casos)} casos", flush=True)
        r = evaluar_alternativa(modelo, prompt, casos, datos, precios, args.workers, args.rpm)
        resumenes.append(r["resumen"])
        slug = f"{modelo.replace('/', '_')}_{prompt}"
        with open(salida / f"detalle_{slug}.jsonl", "w", encoding="utf-8") as fh:
            for f in r["filas"]:
                fh.write(json.dumps(f, ensure_ascii=False) + "\n")
        print(json.dumps(r["resumen"], indent=2, ensure_ascii=False), flush=True)

    _escribir_comparacion(salida, resumenes)


def _escribir_comparacion(salida: Path, resumenes: list[dict]) -> None:
    previos = {}
    ruta_json = salida / "comparacion.json"
    if ruta_json.exists():
        previos = {r["alternativa"]: r for r in json.loads(ruta_json.read_text(encoding="utf-8"))}
    for r in resumenes:
        previos[r["alternativa"]] = r
    todos = sorted(previos.values(), key=lambda r: (-r["acc_caso_correcto"], r["latencia_p50_s"]))
    ruta_json.write_text(json.dumps(todos, indent=2, ensure_ascii=False), encoding="utf-8")

    cols = [("alternativa", "Alternativa"), ("casos", "Casos"), ("acc_caso_correcto", "Casos correctos"),
            ("acc_caso_publicados", "Publicados"), ("acc_caso_propios", "Propios"),
            ("acc_estado", "Estado"), ("acc_lineas", "Líneas"), ("acc_total", "Total"),
            ("acc_fecha_entrega", "Fecha"), ("acc_motivos_revision", "Motivos"),
            ("acc_pendientes", "Pendientes"), ("errores", "Errores"),
            ("latencia_p50_s", "Lat. p50 (s)"), ("latencia_p95_s", "Lat. p95 (s)"),
            ("tokens_entrada_medio", "Tokens entrada"), ("tokens_salida_medio", "Tokens salida"),
            ("costo_1000_pedidos_usd", "USD / 1000 pedidos")]
    lineas = ["| " + " | ".join(t for _, t in cols) + " |", "|" + "---|" * len(cols)]
    for r in todos:
        celdas = []
        for k, _ in cols:
            v = r.get(k)
            celdas.append(f"{v:.1%}" if k.startswith("acc_") and v is not None
                          else ("—" if v is None else str(v).replace("|", "·")))
        lineas.append("| " + " | ".join(celdas) + " |")
    (salida / "comparacion.md").write_text(
        "# Comparación de alternativas\n\nGenerado por `evaluacion/evaluar.py`. "
        "Cada fila es un run del experimento `novadistribuidora-evaluacion` en MLflow.\n\n"
        + "\n".join(lineas) + "\n", encoding="utf-8")


def regenerar_tabla(salida: Path) -> None:
    _escribir_comparacion(salida, [])


if __name__ == "__main__":
    main()
