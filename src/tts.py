import io
import subprocess
import edge_tts

# Parámetros para la configuración de la voz de BMO
VOZ_BMO = "es-ES-ElviraNeural"  # estilo de la voz
PITCH_BMO = "+18Hz"             # tono
RATE_BMO = "+5%"                # velocidad


async def texto_a_audio_bytes(texto: str) -> bytes:
    """
    Convierte una frase de texto en bytes de audio WAV (PCM 16-bit mono 24kHz)
    en memoria RAM usando Edge-TTS + ffmpeg, listo para el I2S de la ESP32.
    """
    if not texto or not texto.strip():
        return b""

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

    mp3_bytes = mp3_buffer.getvalue()
    if not mp3_bytes:
        return b""

    # Convertimos de MP3 a WAV (PCM 16-bit, 1 canal, 24000 Hz) en memoria
    proceso = subprocess.run(
        ["ffmpeg", "-i", "pipe:0", "-ar", "24000", "-ac", "1", "-f", "wav", "pipe:1"],
        input=mp3_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
    )
    return proceso.stdout