"""Configuración leída del entorno (.env). Nada de esto se versiona con valores reales."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _float(nombre: str, defecto: float) -> float:
    try:
        return float(os.getenv(nombre, defecto))
    except ValueError:
        return defecto


@dataclass(frozen=True)
class Config:
    openrouter_api_key: str
    modelo: str
    modelo_respaldo: str | None
    llm_timeout_s: float
    llm_reintentos: int
    insumos_dir: Path
    mlflow_tracking_uri: str | None
    mlflow_experimento: str
    prompt_version: str

    @staticmethod
    def desde_entorno() -> "Config":
        return Config(
            openrouter_api_key=os.getenv("OPENROUTER_API_KEY", ""),
            modelo=os.getenv("NOVA_MODELO", "openai/gpt-6-luna"),
            modelo_respaldo=os.getenv("NOVA_MODELO_RESPALDO", "anthropic/claude-haiku-5.5") or None,
            llm_timeout_s=_float("NOVA_LLM_TIMEOUT_S", 30.0),
            llm_reintentos=int(os.getenv("NOVA_LLM_REINTENTOS", "1")),
            insumos_dir=Path(os.getenv("NOVA_INSUMOS_DIR", "insumos")),
            mlflow_tracking_uri=os.getenv("MLFLOW_TRACKING_URI") or None,
            mlflow_experimento=os.getenv("NOVA_MLFLOW_EXPERIMENTO", "novadistribuidora-pedidos"),
            prompt_version=os.getenv("NOVA_PROMPT", "v2"),
        )
