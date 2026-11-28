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

*Se completa con los resultados de `evidencia/comparacion.md`.*

## 8. Observabilidad y tolerancia a fallas de MLflow

- `mlflow.langchain.autolog()` traza la llamada al modelo (tokens, prompt, salida) y spans
  propios: `interpretar_pedido` → `extraer_con_llm`, `aplicar_politicas`, `redactar_mensaje`,
  con modelo, estado, tokens y costo como atributos y etiquetas.
- MLflow sin reintentos HTTP, timeout de 3 s y exportación asíncrona de trazas: una caída
  nunca bloquea una solicitud.
- Un hilo revisa `MLflow /health` cada 5 s: desactiva el trazado si cae y lo reactiva (y
  configura el experimento si no existía al arrancar) cuando vuelve. `GET /health` hace su
  propia verificación con timeout de 1,5 s y responde `degradado` con el motivo.
- La API no tiene `depends_on` hacia MLflow en Compose.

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
