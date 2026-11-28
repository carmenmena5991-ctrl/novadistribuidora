# Evidencia

Todo se generó con `evaluacion/evaluar.py`, ejecutado desde el contenedor de la API contra el
MLflow del producto (`docker compose`). Ver la decisión en `DECISIONES.md` §7.

## Resultados

- [`comparacion.md`](comparacion.md) / [`comparacion.json`](comparacion.json): calidad por campo,
  latencia (p50/p95), tokens y costo de las 4 alternativas sobre 110 casos (84 publicados +
  26 propios).
- `detalle_<modelo>_<prompt>.jsonl`: una fila por caso con cada calificación, latencia,
  tokens, costo, estado obtenido y esperado, y el error si lo hubo.

## Capturas de MLflow

| Archivo | Qué muestra |
|---|---|
| ![](mlflow_1_comparacion_runs.png) `mlflow_1_comparacion_runs.png` | Los 4 runs del experimento `novadistribuidora-evaluacion` comparados: modelo, prompt y precisión por campo (`acc_caso_correcto`: 1, 1, 0.991, 0.891). |
| ![](mlflow_2_latencia.png) `mlflow_2_latencia.png` | Latencia p50 y p95 por alternativa. |
| ![](mlflow_3_costo.png) `mlflow_3_costo.png` | Costo por 1000 pedidos y por pedido (USD). |
| ![](mlflow_4_evaluacion_por_caso.png) `mlflow_4_evaluacion_por_caso.png` | Evaluación de la alternativa entregada (`gpt-6-luna`, prompt v2): una traza por caso con la respuesta, la esperada y las calificaciones (100 % en `caso_correcto`, `estado`, `fecha_entrega`, `lineas`). |
| ![](mlflow_5_traza_pedido.png) `mlflow_5_traza_pedido.png` | Traza de una solicitud a la API en el experimento `novadistribuidora-pedidos`: `interpretar_pedido` → `extraer_con_llm` (LangChain → `ChatOpenRouter`, 3 K tokens, USD 0.0001) → `aplicar_politicas` (0.28 ms) → `redactar_mensaje`, con entradas y salidas. |
