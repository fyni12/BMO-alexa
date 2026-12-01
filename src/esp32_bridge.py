import io
import wave
import asyncio
import httpx
import websockets

# Pasa los fragmentos de codigo que escucha el microfono en la esp32 

API_URL = "http://localhost:8000/transcribe"


def empaquetar_pcm_a_wav_en_memoria(
    pcm_bytes: bytes,
    sample_rate: int = 16000,
    channels: int = 1,
    sample_width: int = 2,
) -> io.BytesIO:
    buffer_wav = io.BytesIO()
    with wave.open(buffer_wav, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)
    buffer_wav.seek(0)
    return buffer_wav


async def enviar_audio_a_bmo(buffer_wav: io.BytesIO) -> dict:
    async with httpx.AsyncClient(timeout=30.0) as client:
        files = {"file": ("esp32_voz.wav", buffer_wav, "audio/wav")}
        response = await client.post(API_URL, files=files)
        response.raise_for_status()
        return response.json()


# --- RECEPCIÓN DE TROZOS DESDE EL ESP32 ---
async def manejar_esp32(websocket):
    print("ESP32 conectado!")
    # Aquí vamos acumulando los trozos de 1024 bytes en la RAM del PC
    audio_acumulado = bytearray()

    try:
        async for mensaje in websocket:
            # Si el ESP32 manda bytes (trozo de audio PCM del micrófono I2S)
            if isinstance(mensaje, bytes):
                audio_acumulado.extend(mensaje)

            # Si el ESP32 manda el texto "FIN" (terminó de hablar)
            elif isinstance(mensaje, str) and mensaje == "FIN":
                print(f"Audio completo recibido: {len(audio_acumulado)} bytes")

                if len(audio_acumulado) > 0:
                    # 1. Empaquetamos todos los trozos acumulados a WAV en RAM
                    wav_en_ram = empaquetar_pcm_a_wav_en_memoria(bytes(audio_acumulado))

                    # 2. Lo mandamos a tu FastAPI en Docker
                    resultado = await enviar_audio_a_bmo(wav_en_ram)
                    texto_respuesta = resultado.get("mensaje", "")
                    print("BMO responde:", texto_respuesta)

                    # 3. Aquí llamarías a tu función TTS (edge-tts / piper) para que hable
                    # await hablar_tts(texto_respuesta)

                # Limpiamos el búfer para la siguiente frase
                audio_acumulado.clear()

    except websockets.exceptions.ConnectionClosed:
        print("ESP32 desconectado.")


async def main():
    # Escucha en todas las interfaces de red (0.0.0.0) en el puerto 8765
    async with websockets.serve(manejar_esp32, "0.0.0.0", 8765):
        print("Esperando conexión del ESP32 en ws://0.0.0.0:8765 ...")
        await asyncio.Future()  # Mantiene el servidor corriendo siempre


if __name__ == "__main__":
    asyncio.run(main())