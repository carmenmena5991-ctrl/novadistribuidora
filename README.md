# NovaDistribuidora · Toma de pedidos por WhatsApp

Convierte los mensajes informales que los tenderos envían por WhatsApp en pedidos
estructurados y verificables: líneas con precio, descuento y subtotal, total, fecha de
entrega, sustituciones, pendientes para revisión humana y un mensaje de confirmación.

**LangChain + OpenRouter** interpretan el lenguaje; **código probado** aplica las políticas;
**FastAPI** expone el contrato; **MLflow** guarda trazas y evaluaciones; **Docker Compose**
levanta todo con un comando.

```
mensajes ──► LLM (LangChain, salida estructurada)  ──►  reglas.py (código)  ──► mensaje.py ──► respuesta
             qué productos (SKUs candidatos),            unidades, agotados,     plantilla
             cantidad, unidad, acción,                   descuentos, crédito,
             "lo de siempre"                             fecha, estado
                       └────────────── trazas en MLflow (si está disponible) ──────────────┘
```

## Levantar el producto

Requisitos: Docker con Docker Compose v2.

1. **Datos publicados.** Descomprimir el archivo publicado en el GES dentro de `./insumos/`:

   ```
   insumos/
   ├── politicas.md
   ├── catalogo_problemas.md
   ├── datos/{productos,sinonimos,precios_escala,clientes,historial_pedidos}.parquet
   └── ejemplos/mensajes_dev.jsonl
   ```

2. **Credenciales.** `cp .env.example .env` y escribir la clave en `OPENROUTER_API_KEY`.
   El modelo entregado ya viene en `NOVA_MODELO`.

3. **Levantar.**

   ```bash
   docker compose up -d --build
   curl localhost:8000/health          # {"estado": "ok", ...}
   ```

   - API y documentación interactiva: http://localhost:8000/docs
   - MLflow (trazas y evaluaciones): http://localhost:5000

La API no depende de MLflow: si MLflow se detiene, los pedidos se siguen interpretando,
`GET /health` responde `"estado": "degradado"` con el motivo, y las trazas vuelven a llegar
solas cuando MLflow vuelve. Para comprobarlo: `./scripts/prueba_mlflow_caido.sh`.

Si los puertos 8000 o 5000 están ocupados (por ejemplo, por otro proyecto en Docker), hay
que liberarlos antes de `docker compose up`.

**Modelo y respaldo.** `NOVA_MODELO` (por defecto `openai/gpt-6-luna`) interpreta los
mensajes. Si falla, o si alcanza su límite de ritmo, se usa `NOVA_MODELO_RESPALDO`
(`anthropic/claude-haiku-5.5`). Las cuentas nuevas de OpenRouter admiten 20 solicitudes
por minuto por modelo.

## Uso

```bash
curl -s localhost:8000/v1/pedidos/interpretar -H 'content-type: application/json' -d '{
  "cliente_id": "C001",
  "fecha_hora": "2026-11-23T15:20",
  "mensajes": ["Buenas, mándeme 2 fardos de kola 600, una caja de aceite", "y 48 latas de energía max"]
}'
```

| Situación | Código |
|---|---|
| Pedido interpretado (`confirmado`, `requiere_revision` o `fuera_de_alcance`) | 200 |
| Cliente inexistente | 404 |
| Solicitud inválida (campos faltantes, `mensajes` vacía, fecha mal formada, JSON inválido) | 422 con `mensaje` que explica el motivo |
| El modelo no respondió tras los reintentos, o faltan datos/clave | 503 |

## Pruebas

No usan el modelo, MLflow ni los datos publicados (datos sintéticos y un extractor falso):

```bash
docker compose run --rm --no-deps api python -m pytest -q
```

## Reproducir la evaluación

Con el producto levantado (MLflow en marcha y `.env` configurado):

```bash
# Modelo entregado
docker compose run --rm api python evaluacion/evaluar.py --alternativas openai/gpt-6-luna:v2

# Comparación de alternativas (modelo:prompt), como en evidencia/
docker compose run --rm api python evaluacion/evaluar.py --alternativas \
    openai/gpt-6-luna:v2 anthropic/claude-haiku-5.5:v2 deepseek/deepseek-v4.1-flash:v2 openai/gpt-6-luna:v1
```

- Cada alternativa tarda ~6 min: la evaluación limita el ritmo a 18 solicitudes por minuto
  (`--rpm`; con saldo cargado en OpenRouter se puede subir).
- Casos: los 84 publicados (`insumos/ejemplos/mensajes_dev.jsonl`) y 26 propios
  (`evaluacion/casos_propios.jsonl`, mismo formato). `--solo publicados|propios` filtra.
- Cada alternativa es un run del experimento `novadistribuidora-evaluacion` en MLflow, con una
  traza por caso y las calificaciones por campo (estado, líneas, total, fecha, motivos,
  pendientes, sustituciones, mensaje coherente, caso correcto).
- Resultados en `evidencia/comparacion.md`, `evidencia/comparacion.json` y
  `evidencia/detalle_<modelo>_<prompt>.jsonl`.

## Estructura

```
src/novadistribuidora/
  api.py             FastAPI: validación, 404/422/503, /health
  servicio.py        orquestación y spans de MLflow
  extraccion.py      LangChain + OpenRouter, prompts v1/v2, salida estructurada
  reglas.py          políticas del negocio (código puro, probado)
  mensaje.py         confirmación al cliente (plantilla)
  datos.py           carga de los parquet
  esquemas.py        contrato HTTP y esquema de extracción (Pydantic)
  observabilidad.py  MLflow tolerante a caídas
tests/               pruebas sin modelo
evaluacion/          evaluar.py, calificadores.py, casos_propios.jsonl y su generador
evidencia/           comparación y capturas de MLflow
scripts/             prueba de operación con MLflow caído
docker/api/          Dockerfile y requirements con versiones fijas
DECISIONES.md        decisiones, alternativas y justificación
CLAUDE.md            contexto para agentes de programación
```
