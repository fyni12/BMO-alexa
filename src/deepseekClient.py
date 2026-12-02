from datetime import datetime
import json
import os
from openai import AsyncOpenAI
from src.tools import ALARMAS_TOOLS

client = AsyncOpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url="https://api.deepseek.com",
)


async def consultar_deepseek(texto_usuario: str) -> dict:
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")

    response = await client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {
                "role": "system",
                "content": (
                    "Eres BMO, un asistente de voz empotrado en España. "
                    f"Fecha y hora actual: {ahora}. "
                    "REGLAS ESTRICTAS: "
                    "1) Responde SIEMPRE en menos de 45 palabras, de forma natural y directa. "
                    "2) Nunca uses Markdown, asteriscos, listas ni emojis, ya que tu texto se leerá en voz alta. "
                    "3) El reconocedor de voz a veces transcribe tu nombre 'BMO' como 'vimos', 'vino', 'bimo' o 'primo'; "
                    "interprétalo como que te están llamando y nunca lo incluyas en etiquetas de alarmas. "
                    "4) Horario en España (formato 24h HH:MM): '12 y X de la mañana/mediodía' es '12:XX' (NUNCA '00:XX'); "
                    "'12 y X de la noche/madrugada' es '00:XX'; de 1 a 11 de la tarde/noche suma 12 horas ('13:XX' a '23:XX'). "
                    "Si piden una alarma relativa (ej. 'en 15 minutos'), calcúlala a partir de la hora actual."
                ),
            },
            {"role": "user", "content": texto_usuario},
        ],
        tools=ALARMAS_TOOLS,
        tool_choice="auto",
        max_tokens=150,
    )

    mensaje = response.choices[0].message

    if mensaje.tool_calls:
        llamada = mensaje.tool_calls[0].function
        return {
            "tipo": "accion",
            "accion": llamada.name,
            "datos": json.loads(llamada.arguments),
        }

    return {
        "tipo": "chat",
        "respuesta": mensaje.content,
    }