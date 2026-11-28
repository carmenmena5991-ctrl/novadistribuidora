"""Orquestación de una solicitud: cliente -> extracción (LLM) -> políticas (código) -> mensaje."""

from __future__ import annotations

import time
from dataclasses import asdict

from .datos import Datos
from .esquemas import RespuestaPedido, SolicitudInterpretar
from .extraccion import Extractor, Uso
from .mensaje import redactar
from .observabilidad import _seguro, span
from .reglas import construir_pedido


class ClienteNoExiste(LookupError):
    pass


class ServicioPedidos:
    def __init__(self, datos: Datos, extractor: Extractor, trazado_activo=lambda: False) -> None:
        self.datos = datos
        self.extractor = extractor
        self._trazado_activo = trazado_activo

    def interpretar(self, sol: SolicitudInterpretar) -> tuple[RespuestaPedido, Uso, float]:
        cliente = self.datos.clientes.get(sol.cliente_id)
        if cliente is None:
            raise ClienteNoExiste(sol.cliente_id)

        activo = self._trazado_activo()
        t0 = time.perf_counter()
        with span("interpretar_pedido", activo, cliente_id=sol.cliente_id,
                  fecha_hora=sol.fecha_hora, mensajes=sol.mensajes) as raiz:
            with span("extraer_con_llm", activo, mensajes=sol.mensajes) as s:
                extraccion, uso = self.extractor.extraer(sol.mensajes)
                if s is not None:
                    _seguro(lambda: s.set_outputs(extraccion.model_dump()))
                    _seguro(lambda: s.set_attributes({k: v for k, v in asdict(uso).items() if v is not None and k != "extra"}))

            with span("aplicar_politicas", activo, extraccion=extraccion.model_dump()) as s:
                recepcion = sol.fecha_hora_dt
                res = construir_pedido(extraccion, cliente, self.datos, recepcion)
                if s is not None:
                    _seguro(lambda: s.set_outputs({"estado": res.estado, "total": res.total,
                                                   "motivos_revision": res.motivos_revision}))

            with span("redactar_mensaje", activo) as s:
                texto = redactar(res, self.datos, recepcion)
                if s is not None:
                    _seguro(lambda: s.set_outputs(texto))

            respuesta = RespuestaPedido(
                cliente_id=sol.cliente_id,
                estado=res.estado,
                lineas=res.lineas,
                total=res.total,
                fecha_entrega=res.fecha_entrega.isoformat() if res.fecha_entrega else None,
                sustituciones=res.sustituciones,
                pendientes=res.pendientes,
                motivos_revision=res.motivos_revision,
                mensaje_cliente=texto,
            )
            if raiz is not None:
                _seguro(lambda: raiz.set_outputs(respuesta.model_dump()))
                _seguro(lambda: raiz.set_attributes({
                    "modelo": uso.modelo, "estado": res.estado,
                    "tokens_entrada": uso.tokens_entrada, "tokens_salida": uso.tokens_salida,
                    "costo_usd": uso.costo_usd or 0.0, "llamadas_llm": uso.llamadas,
                }))
                _seguro(lambda: _etiquetar_traza(sol.cliente_id, res.estado, uso.modelo))
        return respuesta, uso, time.perf_counter() - t0


def _etiquetar_traza(cliente_id: str, estado: str, modelo: str) -> None:
    import mlflow

    mlflow.update_current_trace(tags={"cliente_id": cliente_id, "estado": estado, "modelo": modelo})
