"""Esquemas Pydantic: contrato HTTP (Anexo) y salida estructurada del modelo."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Motivo = Literal[
    "producto_ambiguo",
    "producto_no_existe",
    "agotado_sin_sustituto",
    "cantidad_no_convertible",
    "credito_excedido",
]
MotivoPendiente = Literal[
    "producto_ambiguo",
    "producto_no_existe",
    "agotado_sin_sustituto",
    "cantidad_no_convertible",
]
Estado = Literal["confirmado", "requiere_revision", "fuera_de_alcance"]

MAX_MENSAJES = 20
MAX_CARACTERES_MENSAJE = 2000


# =========================================================================== API
class SolicitudInterpretar(BaseModel):
    model_config = ConfigDict(extra="ignore")

    cliente_id: str = Field(..., min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    fecha_hora: str = Field(..., description="AAAA-MM-DDTHH:MM, hora de Guatemala")
    mensajes: list[str] = Field(..., min_length=1, max_length=MAX_MENSAJES)

    @field_validator("fecha_hora")
    @classmethod
    def _fecha_hora_valida(cls, v: str) -> str:
        try:
            dt = datetime.strptime(v, "%Y-%m-%dT%H:%M")
        except (ValueError, TypeError):
            raise ValueError("fecha_hora debe tener el formato AAAA-MM-DDTHH:MM (p. ej. 2026-11-23T15:20)")
        if dt.strftime("%Y-%m-%dT%H:%M") != v:
            raise ValueError("fecha_hora debe tener el formato AAAA-MM-DDTHH:MM (p. ej. 2026-11-23T15:20)")
        return v

    @field_validator("mensajes")
    @classmethod
    def _mensajes_validos(cls, v: list[str]) -> list[str]:
        if any(not isinstance(m, str) or not m.strip() for m in v):
            raise ValueError("cada mensaje debe ser un texto no vacío")
        if any(len(m) > MAX_CARACTERES_MENSAJE for m in v):
            raise ValueError(f"cada mensaje admite como máximo {MAX_CARACTERES_MENSAJE} caracteres")
        return v

    @property
    def fecha_hora_dt(self) -> datetime:
        return datetime.strptime(self.fecha_hora, "%Y-%m-%dT%H:%M")


class Linea(BaseModel):
    sku: str
    cantidad: int
    precio_unitario: float
    descuento_pct: float
    subtotal: float


class Sustitucion(BaseModel):
    sku_solicitado: str
    sku_entregado: str
    cantidad: int


class Pendiente(BaseModel):
    motivo: MotivoPendiente
    texto: str
    opciones: list[str] = Field(default_factory=list)


class RespuestaPedido(BaseModel):
    cliente_id: str
    estado: Estado
    lineas: list[Linea]
    total: float
    fecha_entrega: str | None
    sustituciones: list[Sustitucion]
    pendientes: list[Pendiente]
    motivos_revision: list[Motivo]
    mensaje_cliente: str


# ============================================================ salida del modelo
class Mencion(BaseModel):
    """Una mención de producto dentro de los mensajes, en el orden en que aparece."""

    texto: str = Field(description="Fragmento literal del mensaje que menciona el producto, p. ej. '48 latas de energía max'.")
    producto_mencionado: str = Field(description="Solo el nombre del producto tal como lo escribió el cliente, sin cantidad ni unidad, p. ej. 'energía max'.")
    accion: Literal["agregar", "corregir", "quitar"] = Field(
        description="agregar: lo pide. corregir: el cliente corrige la cantidad de un producto ya pedido (vale la nueva cantidad). quitar: pide eliminarlo del pedido."
    )
    skus: list[str] = Field(
        description="SKUs del catálogo a los que puede corresponder. Uno solo si es inequívoco; varios si es ambiguo; lista vacía si la distribuidora no lo vende."
    )
    cantidad: int | None = Field(description="Número que acompaña al producto (convertir palabras a número). null si no se indica.")
    unidad: Literal["unidad_venta", "unidad_suelta", "docena", "no_indicada"] = Field(
        description="unidad_venta: fardo/caja/display/quintal o sus diminutivos. unidad_suelta: botellas, latas, bolsas, bolsitas, sobres, paquetes, unidades. docena: 'docena(s)'. no_indicada: solo el número o nada."
    )

    @field_validator("unidad", mode="before")
    @classmethod
    def _normalizar_unidad(cls, v):
        """Tolera que el modelo escriba la unidad concreta ('quintal', 'latas') en vez de la categoría."""
        if not isinstance(v, str):
            return "no_indicada"
        x = v.strip().lower().replace(" ", "_")
        if x in ("unidad_venta", "unidad_suelta", "docena", "no_indicada"):
            return x
        if x.startswith(("docena",)):
            return "docena"
        if x.startswith(("fard", "caj", "display", "quintal", "paca", "empaque")):
            return "unidad_venta"
        if x.startswith(("botell", "lata", "bols", "sobre", "paquet", "unidad", "rollo", "suelt", "pieza")):
            return "unidad_suelta"
        return "no_indicada"


class ExtraccionPedido(BaseModel):
    """Lo que el modelo extrae de los mensajes. No incluye precios ni cálculos."""

    contiene_pedido: bool = Field(description="true si el cliente está pidiendo productos (incluye 'lo de siempre'). false para consultas, saludos, agradecimientos o reclamos.")
    lo_de_siempre: bool = Field(description="true si pide repetir su pedido habitual ('lo de siempre', 'lo mismo de la otra vez', 'lo de cada semana', 'lo mismo del último pedido').")
    menciones: list[Mencion] = Field(default_factory=list, description="Productos mencionados, en orden de aparición.")
