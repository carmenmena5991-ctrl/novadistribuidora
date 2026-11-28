"""Trazas en MLflow que nunca bloquean ni tumban el servicio.

- Las llamadas HTTP de MLflow se configuran sin reintentos y con timeout corto.
- Las trazas se exportan de forma asíncrona (cola acotada, reintento de exportación corto).
- Un hilo vigila el servidor: configura el experimento cuando MLflow responde por primera vez
  (aunque al arrancar no estuviera) y registra caídas y recuperaciones.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import urllib.request
from contextlib import contextmanager

log = logging.getLogger(__name__)

# Deben fijarse antes de importar mlflow.
os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "3")
os.environ.setdefault("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "true")
os.environ.setdefault("MLFLOW_ASYNC_TRACE_LOGGING_RETRY_TIMEOUT", "10")
os.environ.setdefault("MLFLOW_ASYNC_TRACE_LOGGING_MAX_QUEUE_SIZE", "500")


class Observabilidad:
    def __init__(self, tracking_uri: str | None, experimento: str, intervalo_s: float = 5.0) -> None:
        self.tracking_uri = tracking_uri.rstrip("/") if tracking_uri else None
        self.experimento = experimento
        self.intervalo_s = intervalo_s
        self._configurado = False
        self._activo = False
        self._ultimo_estado = False
        self._ultimo_ping: tuple[float, bool, str | None] = (0.0, False, "sin verificar")
        self._lock = threading.Lock()
        self._detener = threading.Event()

    # --------------------------------------------------------------- estado
    def ping(self, max_edad_s: float = 2.0) -> tuple[bool, str | None]:
        """(disponible, motivo). Consulta /health de MLflow con timeout corto (cache breve)."""
        if not self.tracking_uri:
            return False, "MLFLOW_TRACKING_URI no configurado"
        t, ok, motivo = self._ultimo_ping
        if time.monotonic() - t < max_edad_s:
            return ok, motivo
        try:
            with urllib.request.urlopen(f"{self.tracking_uri}/health", timeout=1.5) as r:
                ok, motivo = r.status == 200, None if r.status == 200 else f"MLflow respondió {r.status}"
        except Exception as e:  # noqa: BLE001
            ok, motivo = False, f"MLflow no disponible en {self.tracking_uri} ({type(e).__name__})"
        self._ultimo_ping = (time.monotonic(), ok, motivo)
        return ok, motivo

    @property
    def activo(self) -> bool:
        return self._activo

    # ------------------------------------------------------------- ciclo
    def iniciar(self) -> None:
        self.verificar()
        if self.tracking_uri:
            threading.Thread(target=self._vigilar, name="vigia-mlflow", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def _vigilar(self) -> None:
        while not self._detener.wait(self.intervalo_s):
            try:
                self.verificar()
            except Exception:  # noqa: BLE001 - el vigía nunca debe morir
                log.exception("error verificando MLflow")

    def verificar(self) -> None:
        """Configura MLflow la primera vez que responde. Después no se toca: si MLflow cae, la
        exportación asíncrona falla en segundo plano sin afectar las solicitudes, y se reanuda
        sola cuando vuelve. (Alternar mlflow.tracing.disable()/enable() dejaba de exportar.)"""
        ok, motivo = self.ping(max_edad_s=0)
        if self._configurado:
            if ok != self._ultimo_estado:
                (log.info if ok else log.warning)("MLflow %s", "disponible" if ok else f"no disponible: {motivo}")
                self._ultimo_estado = ok
            return
        if not ok:
            return
        with self._lock:
            if self._configurado:
                return
            import mlflow

            try:
                mlflow.set_tracking_uri(self.tracking_uri)
                mlflow.set_experiment(self.experimento)
                mlflow.langchain.autolog()
                self._configurado = self._activo = self._ultimo_estado = True
                log.info("MLflow configurado en %s; trazado activo", self.tracking_uri)
            except Exception as e:  # noqa: BLE001
                log.warning("no se pudo configurar MLflow: %s", e)


@contextmanager
def span(nombre: str, activo: bool, **atributos):
    """Span de MLflow si el trazado está activo; si no, no hace nada. Nunca lanza por MLflow."""
    if not activo:
        yield None
        return
    try:
        import mlflow

        cm = mlflow.start_span(name=nombre)
        s = cm.__enter__()
    except Exception:  # noqa: BLE001
        yield None
        return
    try:
        if atributos:
            _seguro(lambda: s.set_inputs(atributos))
        yield s
    except BaseException as e:
        _seguro(lambda: cm.__exit__(type(e), e, e.__traceback__))
        raise
    else:
        _seguro(lambda: cm.__exit__(None, None, None))


def _seguro(f) -> None:
    try:
        f()
    except Exception:  # noqa: BLE001
        log.debug("fallo menor de MLflow ignorado", exc_info=True)
