# Comparación de alternativas

Generado por `evaluacion/evaluar.py`. Cada fila es un run del experimento `novadistribuidora-evaluacion` en MLflow.

| Alternativa | Casos | Casos correctos | Publicados | Propios | Estado | Líneas | Total | Fecha | Motivos | Pendientes | Errores | Lat. p50 (s) | Lat. p95 (s) | Tokens entrada | Tokens salida | USD / 1000 pedidos |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| openai/gpt-6-luna · prompt v2 | 110 | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 0 | 1.482 | 1.938 | 2901.8 | 124.7 | 0.108 |
| anthropic/claude-haiku-5.5 · prompt v2 | 110 | 99.1% | 98.8% | 100.0% | 99.1% | 99.1% | 99.1% | 100.0% | 99.1% | 99.1% | 0 | 1.51 | 2.015 | 5088.8 | 243.6 | 0.631 |
| deepseek/deepseek-v4.1-flash · prompt v2 | 110 | 99.1% | 100.0% | 96.2% | 99.1% | 99.1% | 99.1% | 99.1% | 99.1% | 99.1% | 1 | 1.786 | 3.445 | 3534.8 | 331.0 | 0.375 |
| openai/gpt-6-luna · prompt v1 | 110 | 89.1% | 88.1% | 92.3% | 95.5% | 97.3% | 97.3% | 99.1% | 91.8% | 90.9% | 0 | 1.413 | 1.85 | 1323.8 | 127 | 0.094 |
