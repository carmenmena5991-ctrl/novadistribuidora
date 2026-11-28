"""API HTTP (contrato del Anexo). Los endpoints solo validan y orquestan."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .config import Config
from .datos import Datos
from .esquemas import RespuestaPedido, SolicitudInterpretar
from .extraccion import ErrorExtraccion, ExtractorLLM
from .observabilidad import Observabilidad
from .servicio import ClienteNoExiste, ServicioPedidos

log = logging.getLogger("novadistribuidora")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


_MENSAJES_422 = {
    "missing": "campo obligatorio",
    "too_short": "no puede estar vacío",
    "too_long": "excede el tamaño máximo permitido",
    "string_type": "debe ser un texto",
    "list_type": "debe ser una lista de textos",
    "string_too_short": "no puede estar vacío",
    "string_pattern_mismatch": "solo admite letras, números, guion y guion bajo",
    "json_invalid": "el cuerpo no es un JSON válido",
    "model_attributes_type": "el cuerpo debe ser un objeto JSON",
}


class Estado:
    """Dependencias del proceso; se arman en el arranque o se inyectan en pruebas."""

    def __init__(self) -> None:
        self.servicio: ServicioPedidos | None = None
        self.obs: Observabilidad | None = None
        self.error_arranque: str | None = None
        self.modelo: str | None = None


def _armar(estado: Estado, cfg: Config) -> None:
    estado.obs = Observabilidad(cfg.mlflow_tracking_uri, cfg.mlflow_experimento)
    estado.obs.iniciar()
    try:
        datos = Datos.desde_directorio(cfg.insumos_dir)
    except Exception as e:  # noqa: BLE001
        estado.error_arranque = f"no se pudieron cargar los datos de {cfg.insumos_dir}: {e}"
        log.error(estado.error_arranque)
        return
    try:
        extractor = ExtractorLLM(datos, cfg.modelo, cfg.openrouter_api_key,
                                 prompt_version=cfg.prompt_version, timeout_s=cfg.llm_timeout_s,
                                 reintentos=cfg.llm_reintentos,
                                 modelo_respaldo=cfg.modelo_respaldo)
    except Exception as e:  # noqa: BLE001
        estado.error_arranque = f"no se pudo crear el modelo: {e}"
        log.error(estado.error_arranque)
        return
    estado.modelo = cfg.modelo
    estado.servicio = ServicioPedidos(datos, extractor, trazado_activo=lambda: estado.obs.activo)


def crear_app(estado: Estado | None = None) -> FastAPI:
    inyectado = estado is not None
    estado = estado or Estado()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not inyectado:
            _armar(estado, Config.desde_entorno())
        yield
        if estado.obs:
            estado.obs.detener()

    app = FastAPI(title="NovaDistribuidora · Toma de pedidos por WhatsApp", version="1.0.0",
                  lifespan=lifespan)
    app.state.nova = estado

    @app.exception_handler(RequestValidationError)
    async def _validacion(request: Request, exc: RequestValidationError):
        errores = []
        for e in exc.errors():
            campo = ".".join(str(x) for x in e.get("loc", []) if x != "body") or "cuerpo"
            if e.get("type") == "json_invalid":
                campo = "cuerpo"
            msg = _MENSAJES_422.get(e.get("type", ""), None) or str(e.get("msg", "valor inválido")).removeprefix("Value error, ")
            errores.append(f"{campo}: {msg}")
        return JSONResponse(status_code=422, content={
            "error": "solicitud_invalida",
            "mensaje": "La solicitud no es válida. " + "; ".join(errores),
            "detalles": errores,
        })

    @app.get("/health")
    def health():
        motivos = []
        if estado.error_arranque:
            motivos.append(estado.error_arranque)
        elif estado.servicio is None:
            motivos.append("servicio no inicializado")
        mlflow_ok = False
        if estado.obs is not None:
            mlflow_ok, m = estado.obs.ping()
            if not mlflow_ok:
                motivos.append(m)
        cuerpo = {
            "estado": "ok" if not motivos else "degradado",
            "dependencias": {
                "mlflow": "ok" if mlflow_ok else "no_disponible",
                "interpretacion": "ok" if estado.servicio is not None else "no_disponible",
                "trazado_activo": bool(estado.obs and estado.obs.activo),
            },
            "modelo": estado.modelo,
        }
        if motivos:
            cuerpo["motivo"] = "; ".join(motivos)
        return cuerpo

    @app.post("/v1/pedidos/interpretar", response_model=RespuestaPedido)
    def interpretar(sol: SolicitudInterpretar):
        if estado.servicio is None:
            return JSONResponse(status_code=503, content={
                "error": "servicio_no_disponible",
                "mensaje": estado.error_arranque or "servicio no inicializado"})
        try:
            respuesta, uso, segundos = estado.servicio.interpretar(sol)
        except ClienteNoExiste:
            return JSONResponse(status_code=404, content={
                "error": "cliente_no_existe",
                "mensaje": f"El cliente {sol.cliente_id} no existe."})
        except ErrorExtraccion as e:
            log.error("extracción fallida: %s", e)
            return JSONResponse(status_code=503, content={
                "error": "modelo_no_disponible",
                "mensaje": "No se pudo interpretar el mensaje en este momento; intente de nuevo."})
        log.info("pedido cliente=%s estado=%s total=%.2f lat=%.2fs tokens=%d/%d",
                 sol.cliente_id, respuesta.estado, respuesta.total, segundos,
                 uso.tokens_entrada, uso.tokens_salida)
        return respuesta

    return app


app = crear_app()
