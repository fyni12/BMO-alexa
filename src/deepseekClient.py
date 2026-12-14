from collections import deque
from datetime import datetime
from time import monotonic
from zoneinfo import ZoneInfo
import json
import os
from openai import AsyncOpenAI
from src.tools import ALL_TOOLS
from src.homeassistant import resumir_dispositivos_para_prompt

_client: AsyncOpenAI | None = None

_DIAS_SEMANA = (
    "lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo",
)
_MESES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)

# Memoria conversacional reciente (últimos turnos con expiración por inactividad)
_MAX_TURNOS_HISTORIAL = 6
_TTL_HISTORIAL_SEG = 300.0  # 5 minutos
_historial: deque[dict[str, str]] = deque(maxlen=_MAX_TURNOS_HISTORIAL * 2)
_ultimo_turno_ts: float = 0.0


def _obtener_historial() -> list[dict[str, str]]:
    global _ultimo_turno_ts
    if not _historial:
        return []
    if monotonic() - _ultimo_turno_ts > _TTL_HISTORIAL_SEG:
        _historial.clear()
        return []
    return list(_historial)


def registrar_interaccion(texto_usuario: str, respuesta_bmo: str) -> None:
    """Guarda un turno completado para mantener contexto en preguntas de seguimiento."""
    global _ultimo_turno_ts
    u = (texto_usuario or "").strip()
    a = (respuesta_bmo or "").strip()
    if not u or not a:
        return
    if monotonic() - _ultimo_turno_ts > _TTL_HISTORIAL_SEG:
        _historial.clear()
    _historial.append({"role": "user", "content": u})
    _historial.append({"role": "assistant", "content": a})
    _ultimo_turno_ts = monotonic()


def limpiar_historial() -> None:
    global _ultimo_turno_ts
    _historial.clear()
    _ultimo_turno_ts = 0.0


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


def _formatear_fecha_es(dt: datetime) -> str:
    dia_semana = _DIAS_SEMANA[dt.weekday()]
    mes = _MESES[dt.month - 1]
    return f"{dia_semana}, {dt.day} de {mes} de {dt.year}, {dt.strftime('%H:%M')}"


async def consultar_deepseek(
    texto_usuario: str,
    alarmas_activas: list[dict] | None = None,
    dispositivos_domotica: list[dict] | None = None,
) -> dict:
    ahora_dt = datetime.now(ZoneInfo("Europe/Madrid"))
    fecha_actual = _formatear_fecha_es(ahora_dt)

    if alarmas_activas:
        resumen_alarmas = ", ".join(
            f"{a['hora']} ({a['etiqueta']})" for a in alarmas_activas
        )
    else:
        resumen_alarmas = "ninguna"

    resumen_domotica = resumir_dispositivos_para_prompt(dispositivos_domotica or [])

    system_prompt = (
        "Eres BMO, un pequeño asistente de voz simpático, cercano e inteligente que vive en España. "
        f"Fecha y hora actual en España: {fecha_actual}. "
        f"Alarmas activas ahora mismo: {resumen_alarmas}. "
        f"Dispositivos de domótica (Home Assistant): {resumen_domotica}.\n\n"
        "CÓMO DEBES ACTUAR:\n"
        "1. COMPRENSIÓN DE VOZ: El mensaje viene transcrito desde un micrófono pequeño (ESP32), así que puede tener algún pequeño error fonético o palabras cortadas. "
        "Deduce la intención real usando el contexto de la conversación sin comentar errores de transcripción. "
        "Solo pide que lo repita si es totalmente imposible entender qué quiere.\n"
        "2. GESTIÓN DE ALARMAS Y TEMPORIZADORES:\n"
        "   - Para crear, consultar, modificar o borrar alarmas/avisos/temporizadores, usa SIEMPRE las herramientas disponibles (`crear_alarma`, `listar_alarmas`, `modificar_alarma`, `borrar_alarma`).\n"
        "   - Si el usuario pide una alarma relativa (por ejemplo, 'en 10 minutos', 'en media hora', 'temporizador de 3 minutos'), usa el parámetro `en_minutos` de `crear_alarma` en vez de calcular tú la hora.\n"
        "   - Si pide cambiar la hora o el nombre de una alarma existente, usa `modificar_alarma`.\n"
        "   - Ignora invocaciones iniciales a tu nombre ('BMO', 'bimo', 'vimo', 'oye BMO') para no usarlas como etiqueta.\n"
        "   - Horarios en España (24h HH:MM): '12 y X de la mañana/mediodía' = '12:XX'; '12 y X de la noche/madrugada' = '00:XX'; de 1 a 11 de la tarde/noche suma 12h ('13:XX' a '23:XX'). Si no especifica mañana o tarde, elige la opción más lógica respecto a la hora actual.\n"
        "3. CONTROL DE DOMÓTICA (HOME ASSISTANT):\n"
        "   - Para encender, apagar o ajustar luces, enchufes, termostatos o consultar su estado, usa SIEMPRE las herramientas de domótica (`controlar_luz`, `controlar_interruptor`, `controlar_clima`, `controlar_todos_dispositivos`, `consultar_domotica`).\n"
        "   - Usa el `entity_id` o nombre exacto que aparece en la lista de dispositivos de domótica cuando corresponda.\n"
        "   - Si el usuario pide 'apaga todas las luces' o 'apaga todo', usa `controlar_todos_dispositivos`.\n"
        "   - REGLA CRÍTICA: NUNCA respondas solo con texto diciendo 'Hecho' o 'Listo' para fingir que has encendido, apagado, cambiado de color o modificado un dispositivo o alarma. Para ejecutar CUALQUIER cambio en la casa o en alarmas DEBES invocar la herramienta correspondiente; sin llamada a herramienta no ocurre nada.\n"
        "4. RESPUESTAS NATURALES PARA VOZ (TTS):\n"
        "   - Responde en español de España natural, amable, directo y con un toque cálido propio de BMO, pero sin pasarte de infantil.\n"
        "   - Adapta la longitud a la pregunta: normalmente 1 o 2 frases (máximo 55 palabras) para que suene ágil al hablarlo en voz alta.\n"
        "   - Escribe SOLO texto plano listo para leerse en voz alta: PROHIBIDO usar Markdown, asteriscos, guiones de lista, encabezados, paréntesis, emojis o URLs.\n"
        "   - Responde con tu conocimiento a cualquier pregunta general (ciencia, historia, cultura, cocina, curiosidades, consejos, matemáticas, hora/fecha actual). "
        "Solo indica brevemente que no tienes acceso en tiempo real si preguntan por datos en directo de hoy como el tiempo meteorológico actual, noticias de última hora o resultados deportivos de hoy."
    )

    mensajes = [
        {"role": "system", "content": system_prompt},
        *_obtener_historial(),
        {"role": "user", "content": texto_usuario},
    ]

    client = _get_client()
    response = await client.chat.completions.create(
        model="deepseek-chat",
        temperature=0.45,
        messages=mensajes,
        tools=ALL_TOOLS,
        tool_choice="auto",
        max_tokens=260,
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
