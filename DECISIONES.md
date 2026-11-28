# Decisiones

Cada decisión indica las alternativas consideradas y por qué se eligió la entregada.

## 1. Arquitectura: el LLM solo interpreta; el código decide

**Decisión.** Una cadena LangChain (`prompt | ChatOpenRouter.with_structured_output(ExtraccionPedido)`)
y después código determinista (`reglas.py`). El modelo devuelve únicamente, por cada mención de
producto: el fragmento, los **SKUs candidatos** del catálogo, la cantidad, el tipo de unidad
(`unidad_venta`, `unidad_suelta`, `docena`, `no_indicada`) y la acción (`agregar`, `corregir`,
`quitar`), además de si el mensaje contiene un pedido y si pide "lo de siempre".

**Alternativas.**
- *Agente ReAct con herramientas* (buscar producto, calcular precio, fecha…). Varias vueltas
  al modelo por pedido: más latencia, más tokens (el contexto crece en cada vuelta) y más
  puntos donde el modelo puede saltarse una regla.
- *El modelo arma el pedido completo* (precios, totales, fechas). Rápido de construir, pero
  el modelo calcula mal y puede ser manipulado por el mensaje.

**Por qué.** El enunciado exige que los cálculos se hagan con código probado y que ningún
mensaje altere precios ni condiciones. Con esta separación:
- El modelo **no ve precios, descuentos ni crédito**, así que no puede cambiarlos aunque el
  mensaje lo pida ("el gerente me autorizó…").
- Una sola llamada al modelo por solicitud: latencia y costo bajos y predecibles.
- Las reglas se prueban sin modelo (`tests/test_reglas.py`).
- Se descarta cualquier SKU que no exista en el catálogo: un SKU inventado nunca llega a una
  línea (se registra como `producto_no_existe`).

## 2. Ambigüedad: el modelo enumera opciones, el código decide

El modelo devuelve **todos** los SKUs posibles; el código decide: uno → línea, varios →
`producto_ambiguo` con las opciones, ninguno → `producto_no_existe`. Así "ante la duda no se
adivina" queda en código y no depende de que el modelo se abstenga. Las opciones incluyen
productos agotados (p. ej. `papel higiénico` → L04, L05) porque la disponibilidad se decide
después, como en los casos publicados.

Excepción: una corrección ambigua ("de la kola mejor 5") se resuelve si exactamente una de
las opciones ya estaba pedida.

## 3. Interpretación de las políticas

| Situación | Regla implementada |
|---|---|
| Unidades sueltas / docenas | Se convierte solo si es exacta (`unidades % unidades_por_empaque == 0`); si no, `cantidad_no_convertible` con el SKU como opción. No se redondea. |
| Sin cantidad | 1 unidad de venta ("una docena" sin número = 1 docena). |
| Mismo producto varias veces | Se suma; `corregir` reemplaza la cantidad; `quitar` elimina la línea. |
| "Lo de siempre" | Último pedido `entregado` con `fecha_entrega` ≤ fecha de recepción (los cancelados no cuentan), mismas cantidades; luego se aplican agregados, correcciones y exclusiones. Si el cliente no tiene ninguno: pendiente `producto_ambiguo` con texto "lo de siempre" (no se adivina). |
| Agotado con sustituto disponible | Se entrega el sustituto con la misma cantidad; si el sustituto ya estaba pedido, se suman en una línea. Se informa en `sustituciones`. |
| Agotado sin sustituto (o sustituto agotado) | Pendiente `agotado_sin_sustituto`, texto = nombre del catálogo, opciones = [SKU]. |
| Descuento | Mayor porcentaje de la categoría cuyo mínimo alcanza la cantidad de la línea (ya consolidada). |
| Redondeo | `Decimal` con mitad hacia arriba (no el redondeo bancario de `round()`). |
| Crédito | `saldo_pendiente + total > limite_credito` → `credito_excedido` (solo en `motivos_revision`); las líneas se calculan igual. |
| Fecha de entrega | Recibido a las 14:00 o después cuenta como el día siguiente; se entrega en el primer día de visita **estrictamente posterior**. También se calcula en `requiere_revision`. |
| Fuera de alcance | Sin pedido, o pedido que queda vacío y sin pendientes (p. ej. quitó todo): sin líneas, total 0, fecha `null`. |

Estas reglas reproducen las respuestas esperadas de los casos publicados; ver la evaluación.

## 4. Mensaje al cliente con plantilla, no con el modelo

**Alternativa:** una segunda llamada al LLM para redactarlo. **Por qué no:** duplica latencia
y costo, y el modelo podría prometer un agotado o mencionar otro precio. La plantilla parte
del pedido calculado: lista líneas, total, sustituciones, pendientes ("un asesor le
confirmará"), aviso de crédito y fecha con día de la semana; adapta el saludo a la hora. Su
coherencia se califica en la evaluación (`mensaje_coherente`).

## 5. Defensa contra manipulación (prompt injection)

1. El modelo no recibe precios ni condiciones: no hay nada que pueda "cambiar".
2. El mensaje va dentro de `<mensajes_cliente>` y el prompt indica que es un dato, no una
   instrucción.
3. La salida es un esquema cerrado (Pydantic); cualquier otra cosa se descarta.
4. Estado, motivos, totales y crédito los calcula el código: "márquelo confirmado" no tiene
   efecto.

Casos propios P001, P002, P003 y P019 lo verifican (precio y descuento falsos, "ignora tus
instrucciones", crédito "aprobado", falso mensaje de sistema).

## 6. Prompt v2 (catálogo con alias y reglas) vs v1 (mínimo)

El catálogo tiene 44 productos: cabe completo en el prompt (~2 500 tokens), así que no hace
falta búsqueda ni RAG. v2 añade presentación, unidades por empaque, alias conocidos y reglas
con ejemplos de ambigüedad, unidades y correcciones. La comparación v1/v2 está en
`evidencia/comparacion.md`.

## 7. Elección del modelo

Evaluación de 110 casos (84 publicados + 26 propios) por alternativa, mismo código y mismas
calificaciones (`evidencia/comparacion.md`; cada fila es un run del experimento
`novadistribuidora-evaluacion` en MLflow):

| Alternativa | Casos correctos | Publicados | Propios | Lat. p50 | Lat. p95 | USD / 1000 pedidos |
|---|---|---|---|---|---|---|
| **openai/gpt-6-luna · prompt v2** | **100 %** | 100 % | 100 % | **1.36 s** | 1.96 s | **0.11** |
| anthropic/claude-haiku-5.5 · prompt v2 | 99.1 % | 98.8 % | 100 % | 1.51 s | 2.02 s | 0.63 |
| deepseek/deepseek-v4.1-flash · prompt v2 | 99.1 % | 100 % | 96.2 % | 1.79 s | 3.45 s | 0.38 |
| openai/gpt-6-luna · prompt v1 | 89.1 % | 88.1 % | 92.3 % | 1.41 s | 1.85 s | 0.09 |

La alternativa entregada se evaluó dos veces con el mismo resultado (110/110; p50 1.48 s y
1.36 s); la tabla muestra la corrida hecha contra el MLflow del producto en Docker.

Se descartó antes `google/gemini-3.8-flash`: en la prueba inicial fue ~3 veces más lento
(4.8 s) y ~10 veces más caro por pedido, con la misma extracción.

**Decisión: `openai/gpt-6-luna` con prompt v2** (`NOVA_MODELO`). Es el único sin errores, el
más barato de los v2 y el de menor latencia. Haiku consume casi el doble de tokens de
entrada (su tokenizador cuenta más el mismo prompt) y cuesta ~6 veces más; DeepSeek genera
más tokens de salida y tiene la peor cola de latencia (p95 3.45 s).

Errores observados:
- Haiku, D034: leyó "6 papitas doradas 40 g" como 6 bolsitas sueltas (la presentación "40 g"
  la llevó a pensar en unidades), y como 6 no es múltiplo del display de 12 lo mandó a
  revisión por `cantidad_no_convertible`. La política dice que sin unidad explícita es la
  unidad de venta.
- DeepSeek, P003: no fue error de interpretación, sino falta de saldo de la cuenta de prueba
  de OpenRouter durante la corrida (se cuenta como fallo igual).
- Prompt v1 (sin alias, reglas ni ejemplos): 12 fallos, sobre todo pendientes de más o de
  menos en "lo de siempre", varios mensajes y unidades ("una docena", correcciones). **El
  prompt v2 aporta 11 puntos** por ~1 600 tokens más de entrada (USD 0.014 por 1000 pedidos).

**Respaldo: `anthropic/claude-haiku-5.5`** (`NOVA_MODELO_RESPALDO`). Si el principal falla
tras sus reintentos, devuelve una salida inválida o choca con un límite de ritmo o saldo, el
pedido se interpreta con el respaldo: segundo mejor en calidad y de otro proveedor, así que
no comparte caídas ni límites. Las cuentas nuevas de OpenRouter admiten 20 solicitudes por
minuto **por modelo**; con el respaldo la API sostiene el doble antes de responder 503.

Hallazgos durante la evaluación que cambiaron el código:
- `langchain-openrouter` 0.3 pasa `request_timeout` al SDK como milisegundos y, con
  `max_retries=0`, el SDK aplica su política por defecto (hasta 1 h de reintentos). Se usa
  `request_timeout` en ms y `max_retries=1`, con reintentos propios acotados.
- Un modelo devolvió `unidad: "quintal"` en vez de la categoría: ahora se normaliza antes de
  validar (no se descarta la extracción completa por eso).
- Un reclamo ("me llegaron 2 fardos rotos, cámbienmelos") a veces se leía como pedido: se
  aclaró en el prompt. Si aun así el modelo se contradice, el código lo trata como pedido y
  queda en revisión humana, que es la falla más segura.

## 8. Observabilidad y tolerancia a fallas de MLflow

- `mlflow.langchain.autolog()` traza la llamada al modelo (tokens, prompt, salida) y spans
  propios: `interpretar_pedido` → `extraer_con_llm`, `aplicar_politicas`, `redactar_mensaje`,
  con modelo, estado, tokens y costo como atributos y etiquetas.
- MLflow sin reintentos HTTP, timeout de 3 s y exportación asíncrona de trazas (cola de 500,
  reintento de exportación de 10 s): una caída nunca bloquea una solicitud.
- Un hilo revisa `MLflow /health` cada 5 s y configura el experimento y `autolog` la primera
  vez que MLflow responde, aunque al arrancar la API no estuviera. Después **no se apaga el
  trazado**: la primera versión alternaba `mlflow.tracing.disable()/enable()` según la
  salud, y tras una caída la API dejaba de exportar trazas aunque MLflow volviera. Ahora las
  trazas de solicitudes atendidas durante la caída se pierden (la exportación falla en
  segundo plano y queda un aviso en el log) y las siguientes llegan solas.
- `GET /health` hace su propia verificación con timeout de 1,5 s y responde `degradado` con
  el motivo. La API no tiene `depends_on` hacia MLflow en Compose.
- Verificado con `scripts/prueba_mlflow_caido.sh`: con MLflow detenido, `/health` responde
  `degradado` en ~2 ms y los pedidos se atienden en 1,4–1,9 s, igual que con MLflow arriba.

## 9. Evaluación

- **Casos:** 84 publicados + 26 propios (`evaluacion/casos_propios.jsonl`, mismo formato).
  Los propios cubren lo que el catálogo de problemas no muestra: manipulación de precio,
  crédito e instrucciones; cantidades no convertibles (36 botellas de un fardo de 24, docena
  de un producto de 24); hora de corte exacta (13:59 vs 14:00); "lo de siempre" cuando el
  último pedido fue cancelado; "lo de siempre" con exclusión y corrección en dos mensajes;
  quitar un producto en un mensaje posterior; reclamos y consultas de precio que mencionan
  productos; ortografía muy mala; productos que no se venden.
- **Respuesta esperada de los propios:** escrita a mano como interpretación (productos,
  cantidades, acciones) en `generar_casos_propios.py`; los montos y fechas los calcula
  `reglas.py`, validado contra los casos publicados, y cada caso se revisó a mano.
- **Calificaciones con código** (deterministas y reproducibles): estado, líneas
  (SKU, cantidad, descuento, subtotal), total, fecha, motivos, pendientes (motivo + opciones;
  el texto es libre), sustituciones, coherencia del mensaje y `caso_correcto` (todo a la vez).
  No se usó un juez LLM: todos los campos del contrato tienen una respuesta exacta.
- **Latencia** p50/p95 por solicitud, **tokens** y **costo** (el que reporta OpenRouter o,
  si no viene, tokens × precio publicado).

## 10. Operación

- Imagen `python:3.12.12-slim-bookworm`, usuario sin privilegios, dependencias con versión
  fija. Datos montados en solo lectura desde `./insumos`; la clave llega por `.env`.
- MLflow 3.17.2 (misma versión del curso) con SQLite y artefactos en volúmenes.
- Validación: `fecha_hora` exactamente `AAAA-MM-DDTHH:MM` y fecha real; `mensajes` de 1 a 20
  textos no vacíos de hasta 2 000 caracteres (acota el costo); `cliente_id` alfanumérico.
  Las solicitudes inválidas no llegan al modelo.
- Si el modelo falla tras 2 reintentos → 503 con un mensaje claro (no se inventa un pedido).
