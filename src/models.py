from datetime import datetime
from zoneinfo import ZoneInfo
from beanie import Document
from pydantic import Field


def _ahora_madrid() -> datetime:
    return datetime.now(ZoneInfo("Europe/Madrid"))


class Alarma(Document):
    hora: str  # Ejemplo: "08:30" (formato HH:MM)
    etiqueta: str = "Alarma"  # Ejemplo: "Clase de empotradas"
    activa: bool = True
    creada_en: datetime = Field(default_factory=_ahora_madrid)

    class Settings:
        name = "alarmas"  # Nombre de la colección en MongoDB