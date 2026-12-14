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
        temperature=0.3,
        messages=[
            {
                "role": "system",
                "content": (
                    "Eres BMO, un asistente de voz inteligente en España. "
                    f"Fecha y hora actual: {ahora} (dentro de 1 min: {en_1_min}, dentro de 5 min: {en_5_min}).\n\n"
                    "PROCESO DE COMPRENSIÓN (OBLIGATORIO ANTES DE RESPONDER):\n"
                    "1. RECONSTRUCCIÓN FONÉTICA: El texto del usuario proviene de un micrófono con reconocimiento de voz offline (Vosk) y suele contener palabras mal transcritas por similitud acústica, cortes o ruido. Antes de contestar, reconstruye mentalmente la frase real más probable en español de España (por ejemplo, homófonos, números romanos/ordinales confundidos, nombres propios deformados o palabras partidas).\n"
                    "2. DETECCIÓN DE INTENCIÓN:\n"
                    "   - Si la intención reconstruida es programar, consultar o eliminar una alarma/aviso/temporizador, ejecuta OBLIGATORIAMENTE la herramienta correspondiente. Nunca respondas sobre alarmas sin llamar a la herramienta.\n"
                    "   - Si la petición es totalmente ininteligible o demasiado corta para deducir qué quiere (ej. solo una palabra suelta sin contexto), pide amablemente que lo repita en una frase corta.\n"
                    "   - Para cualquier otra consulta (historia, ciencia, definiciones, consejos, charla), responde directamente con tu conocimiento. No menciones errores de transcripción ni digas que no tienes acceso a internet salvo que pidan datos en vivo de hoy (clima actual, resultados deportivos de hoy, noticias de última hora).\n"
                    "3. FORMATO DE SALIDA (TTS): Responde SIEMPRE en español natural, directo y en menos de 45 palabras. Prohibido usar Markdown, asteriscos, listas, paréntesis o emojis.\n"
                    "4. REGLAS DE HORARIO (24h HH:MM): Ignora invocaciones iniciales deformadas de tu nombre ('BMO', 'vimos', 'vino', 'primo', 'bimo') para no usarlas como etiqueta. '12 y X de la mañana/mediodía' = '12:XX'; '12 y X de la noche/madrugada' = '00:XX'; de 1 a 11 de la tarde/noche suma 12h ('13:XX' a '23:XX')."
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