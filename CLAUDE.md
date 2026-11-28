# Contexto para agentes de programación

Servicio de toma de pedidos por WhatsApp para NovaDistribuidora (Laboratorio 3, Product
Development). El contrato HTTP del enunciado (Anexo) es inviolable: no se omiten ni renombran
campos, y los valores de `estado`, `motivo` y `motivos_revision` son solo los del Anexo.

## Arquitectura (no romper esta separación)
- `extraccion.py`: único lugar que llama al LLM (LangChain `ChatOpenRouter.with_structured_output`).
  El modelo SOLO devuelve `ExtraccionPedido` (menciones -> SKUs candidatos, cantidad, unidad,
  acción, "lo de siempre"). Nunca recibe precios, descuentos ni crédito.
- `reglas.py`: Python puro, sin LLM ni FastAPI. Implementa `insumos/politicas.md`: conversión de
  unidades, sumas/correcciones/quitar, agotados y sustitutos, descuentos, redondeo mitad hacia
  arriba (Decimal), crédito, hora de corte 14:00, fecha de entrega y estado.
- `mensaje.py`: confirmación al cliente con plantilla a partir del pedido calculado.
- `servicio.py` orquesta; `api.py` solo valida y traduce errores (404, 422, 503).
- `observabilidad.py`: MLflow nunca debe bloquear ni tumbar la API (sin reintentos, timeout
  corto, export asíncrono, vigía que activa/desactiva el trazado).

## Reglas
- Datos (`insumos/`) y credenciales (`.env`) nunca al repositorio ni a las imágenes.
- Toda regla nueva del negocio va en `reglas.py` con su prueba en `tests/test_reglas.py`.
- Las pruebas no dependen del modelo, de MLflow ni de los datos publicados (datos sintéticos
  en `tests/conftest.py`, `ExtractorFalso`).
- Cambios de prompt o modelo se justifican con `evaluacion/evaluar.py` y se anotan en
  `DECISIONES.md`.
- Versiones fijas en `docker/api/requirements.txt`.

## Comandos
- Pruebas: `docker compose run --rm --no-deps api python -m pytest -q`
- Levantar: `docker compose up -d --build` · Salud: `curl localhost:8000/health`
- Evaluación: `docker compose run --rm api python evaluacion/evaluar.py --alternativas <modelo>:v2`
- Regenerar casos propios: `python evaluacion/generar_casos_propios.py`
