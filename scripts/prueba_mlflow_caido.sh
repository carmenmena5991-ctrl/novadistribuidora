#!/usr/bin/env bash
# Prueba de operación: la API sigue respondiendo con MLflow caído, /health lo refleja y las
# trazas se reanudan cuando MLflow vuelve. Requiere el producto levantado (docker compose up).
set -u
API=${API:-http://localhost:8000}
P='{"cliente_id":"C040","fecha_hora":"2026-11-24T18:13","mensajes":["dos displays de chicharritos y un display de galleta crac"]}'

pedido() { curl -s -o /dev/null -w "  pedido: HTTP %{http_code} en %{time_total}s\n" "$API/v1/pedidos/interpretar" -H 'content-type: application/json' -d "$P"; }
salud()  { echo "  health: $(curl -s "$API/health")"; }

echo "1) MLflow arriba"; salud; pedido
echo "2) Detengo MLflow"; docker compose stop mlflow >/dev/null 2>&1; sleep 3; salud; pedido; pedido
echo "3) Levanto MLflow"; docker compose start mlflow >/dev/null 2>&1
for _ in $(seq 1 40); do curl -s "$API/health" | grep -q '"estado":"ok"' && break; sleep 2; done
salud; pedido
