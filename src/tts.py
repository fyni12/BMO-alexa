import io
import edge_tts

# Parametros para la configuración de la voz de BMO
VOZ_BMO = "es-ES-ElviraNeural" # estilo de la voz
PITCH_BMO = "+18Hz" # tonos
RATE_BMO = "+5%" # velocidad


async def texto_a_audio_bytes(texto: str) -> bytes:
    """
    Convierte una frase de texto en bytes de audio MP3 en memoria RAM
    usando Edge-TTS, sin guardar archivos temporales en disco.
    """
    if not texto or not texto.strip():
        return b""

    communicate = edge_tts.Communicate(
        text=texto,
        voice=VOZ_BMO,
        pitch=PITCH_BMO,
        rate=RATE_BMO
    )

    audio_buffer = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_buffer.write(chunk["data"])

    return audio_buffer.getvalue()