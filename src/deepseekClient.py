from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import json
import os
from openai import AsyncOpenAI
from src.tools import ALARMAS_TOOLS

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if not api_key:
            raise RuntimeError("DEEPSEEK_API_KEY no está configurada en las variables de entorno.")
        _client = AsyncOpenAI(
            api_key=api_key,
            base_url="https://api.deepseek.com",
            timeout=30.0,
        )
    return _client


async def consultar_deepseek(texto_usuario: str) -> dict:
    ahora_dt = datetime.now(ZoneInfo("Europe/Madrid"))
    ahora = ahora_dt.strftime("%Y-%m-%d %H:%M")
    en_1_min = (ahora_dt + timedelta(minutes=1)).strftime("%H:%M")
    en_5_min = (ahora_dt + timedelta(minutes=5)).strftime("%H:%M")

    client = _get_client()
    response = await client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {
                "role": "system",
                "content": (
                    "Eres BMO, un asistente de voz empotrado en España. "
                    f"Fecha y hora actual: {ahora}. "
                    f"Referencias rápidas: dentro de 1 minuto es {en_1_min}; dentro de 5 minutos es {en_5_min}. "
                    "REGLAS ESTRICTAS: "
                    "1) Si el usuario menciona 'alarma', 'despiértame' o 'avísame', USA OBLIGATORIAMENTE una herramienta (crear, listar, borrar o borrar todas). Nunca respondas sin ejecutar la herramienta. "
                    "2) Si piden 'en un minuto' o 'dentro de un minuto' (incluso si Vosk transcribe algo parecido como 'en un menú' junto a 'alarma'), usa exactamente la hora "
                    f"'{en_1_min}'. "
                    "3) Responde SIEMPRE en menos de 45 palabras, sin Markdown, asteriscos, listas ni emojis. "
                    "4) El reconocedor de voz a veces transcribe 'BMO' como 'vimos', 'vino', 'bimo' o 'primo'; ignóralo y nunca lo pongas como etiqueta. "
                    "5) Horario España 24h (HH:MM): '12 y X de la mañana/mediodía' es '12:XX'; '12 y X de la noche/madrugada' es '00:XX'; de 1 a 11 de la tarde/noche suma 12h ('13:XX' a '23:XX')."
                ),
            },
            {"role": "user", "content": texto_usuario},
        ],
        tools=ALARMAS_TOOLS,
        tool_choice="auto",
        max_tokens=200,
    )

    mensaje = response.choices[0].message

    if mensaje.tool_calls:
        acciones = []
        for tool_call in mensaje.tool_calls:
            llamada = tool_call.function
            try:
                datos = json.loads(llamada.arguments) if llamada.arguments else {}
                if not isinstance(datos, dict):
                    datos = {}
            except json.JSONDecodeError:
                datos = {}
            acciones.append({
                "accion": llamada.name,
                "datos": datos,
            })
        return {
            "tipo": "acciones",
            "acciones": acciones,
        }

    return {
        "tipo": "chat",
        "respuesta": (mensaje.content or "").strip(),
    }