import asyncio
import io
import re
import subprocess
import edge_tts

# Parámetros para la configuración de la voz de BMO
VOZ_BMO = "es-ES-ElviraNeural"
PITCH_BMO = "+18Hz"
RATE_BMO = "+5%"

_URL_RE = re.compile(r"https?://\S+")
_MARKDOWN_RE = re.compile(r"[*_`#~>|]+")
_BULLET_RE = re.compile(r"(?m)^\s*[-•]\s+")
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002700-\U000027BF"
    "\U00002600-\U000026FF"
    "]+",
    flags=re.UNICODE,
)
_ESPACIOS_RE = re.compile(r"\s+")


def limpiar_texto_tts(texto: str) -> str:
    """Limpia Markdown, emojis y símbolos que suenan mal al sintetizar voz."""
    limpio = _URL_RE.sub("", texto)
    limpio = _BULLET_RE.sub("", limpio)
    limpio = _MARKDOWN_RE.sub("", limpio)
    limpio = _EMOJI_RE.sub("", limpio)
    limpio = limpio.replace("\n", ". ")
    limpio = _ESPACIOS_RE.sub(" ", limpio).strip()
    return limpio


async def _descargar_tts_mp3(texto: str) -> bytes:
    communicate = edge_tts.Communicate(
        text=texto,
        voice=VOZ_BMO,
        pitch=PITCH_BMO,
        rate=RATE_BMO,
    )

    mp3_buffer = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            mp3_buffer.write(chunk["data"])
    return mp3_buffer.getvalue()


async def texto_a_audio_bytes(texto: str) -> bytes:
    """
    Convierte una frase de texto en bytes de audio PCM crudo (16-bit signed LE,
    mono, 24kHz) ecualizado y comprimido para altavoces pequeños con ffmpeg.
    """
    texto_limpio = limpiar_texto_tts(texto or "")
    if not texto_limpio:
        return b""

    mp3_bytes = await asyncio.wait_for(_descargar_tts_mp3(texto_limpio), timeout=20.0)
    if not mp3_bytes:
        return b""

    # Cadena de audio: filtro paso alto + compresor vocal + realce de claridad + limitador
    filtros_audio = (
        "highpass=f=180,"
        "acompressor=threshold=-18dB:ratio=3:attack=10:release=100:makeup=4dB,"
        "equalizer=f=3000:t=q:w=1.5:g=4,"
        "alimiter=limit=0.95"
    )

    proceso = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-i", "pipe:0",
        "-af", filtros_audio,
        "-ar", "24000",
        "-ac", "1",
        "-f", "s16le",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )

    try:
        stdout, _ = await asyncio.wait_for(
            proceso.communicate(input=mp3_bytes),
            timeout=20.0,
        )
    except asyncio.TimeoutError:
        proceso.kill()
        await proceso.communicate()
        raise RuntimeError("Timeout ejecutando ffmpeg para convertir audio TTS.")

    if proceso.returncode != 0:
        raise RuntimeError(f"ffmpeg falló convirtiendo TTS (código {proceso.returncode}).")

    return stdout


def generar_tono_alarma_pcm() -> bytes:
    """Genera el estribillo completo de Jingle Bells estilo chiptune BMO (24kHz mono, ~8.1s)."""
    # Do5=523.25, Re5=587.33, Mi5=659.25, Fa5=698.46, Sol5=783.99
    notas = [
        # Parte 1: Mi-Mi-Mi, Mi-Mi-Mi, Mi-Sol-Do-Re-Mi
        (659.25, 0.00, 0.22),
        (659.25, 0.25, 0.47),
        (659.25, 0.50, 0.90),
        (659.25, 1.00, 1.22),
        (659.25, 1.25, 1.47),
        (659.25, 1.50, 1.90),
        (659.25, 2.00, 2.22),
        (783.99, 2.25, 2.47),
        (523.25, 2.50, 2.82),
        (587.33, 2.85, 3.05),
        (659.25, 3.10, 3.85),

        # Parte 2: Fa-Fa-Fa-Fa, Fa-Mi-Mi-Mi, Mi-Re-Re-Mi-Re-Sol
        (698.46, 4.00, 4.22),
        (698.46, 4.25, 4.47),
        (698.46, 4.50, 4.75),
        (698.46, 4.78, 4.98),
        (698.46, 5.00, 5.22),
        (659.25, 5.25, 5.47),
        (659.25, 5.50, 5.75),
        (659.25, 5.78, 5.98),
        (659.25, 6.00, 6.22),
        (587.33, 6.25, 6.47),
        (587.33, 6.50, 6.72),
        (659.25, 6.75, 6.97),
        (587.33, 7.00, 7.40),
        (783.99, 7.45, 7.95),
    ]

    terminos = []
    for freq, inicio, fin in notas:
        # Envolvente exponencial suave para que cada nota suene a campanilla retro sin "clics"
        env = f"exp(-3.5*(t-{inicio}))*between(t,{inicio},{fin})"
        terminos.append(
            f"(0.28*sin(2*PI*{freq}*t)+0.09*sin(4*PI*{freq}*t))*{env}"
        )

    expr = "+".join(terminos)
    filtro_melodia = f"aevalsrc='{expr}':d=8.1:s=24000"

    proceso = subprocess.run(
        [
            "ffmpeg",
            "-f", "lavfi",
            "-i", filtro_melodia,
            "-ac", "1",
            "-ar", "24000",
            "-f", "s16le",
            "pipe:1",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=20,
    )
    return proceso.stdout