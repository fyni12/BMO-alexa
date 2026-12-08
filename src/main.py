import os
import argparse
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, File, HTTPException, WebSocket, WebSocketDisconnect
from motor.motor_asyncio import AsyncIOMotorClient
from beanie import init_beanie
import uvicorn
import io
import wave

from src.transcriber import AudioTranscriber, AudioProcessingError
from src.services import procesar_alarma
from src.models import Alarma
from src.tts import texto_a_audio_bytes, generar_tono_alarma_pcm

esp32_websocket: WebSocket | None = None


async def enviar_audio_a_esp32(ws: WebSocket, pcm_bytes: bytes):
    """Envía audio PCM crudo (24kHz 16-bit mono) en bloques de 4KB a la ESP32."""
    chunk_size = 4096
    for i in range(0, len(pcm_bytes), chunk_size):
        await ws.send_bytes(pcm_bytes[i:i + chunk_size])
    await ws.send_text("FIN_AUDIO")


async def vigilante_alarmas():
    """Bucle en segundo plano que dispara las alarmas cuando llega su hora."""
    tono_pcm = await asyncio.to_thread(generar_tono_alarma_pcm)
    print("Vigilante de alarmas iniciado (Zona horaria: Europe/Madrid).")

    while True:
        try:
            ahora_hhmm = datetime.now(ZoneInfo("Europe/Madrid")).strftime("%H:%M")
            ahora_sin_cero = ahora_hhmm.lstrip("0") if not ahora_hhmm.startswith("00:") else ahora_hhmm

            alarmas_pendientes = await Alarma.find(
                Alarma.activa == True,
                {"hora": {"$in": [ahora_hhmm, ahora_sin_cero]}},
            ).to_list()

            for alarma in alarmas_pendientes:
                alarma.activa = False
                await alarma.save()

                print(f"¡SONANDO ALARMA! ({ahora_hhmm}) -> {alarma.hora} - {alarma.etiqueta} | WS: {esp32_websocket is not None}")

                if esp32_websocket is not None:
                    try:
                        frase = f"Son las {alarma.hora}. Alarma de {alarma.etiqueta}."
                        await esp32_websocket.send_json({
                            "accion": "sonar_alarma",
                            "mensaje": frase,
                            "datos": {"hora": alarma.hora, "etiqueta": alarma.etiqueta},
                        })

                        silencio = b"\x00" * 24000  # 0.5s de pausa entre repeticiones
                        audio_completo = (tono_pcm + silencio) * 3  # Melodía instrumental 3 veces (~13s)
                        await enviar_audio_a_esp32(esp32_websocket, audio_completo)
                    except Exception as e:
                        print(f"Error enviando alarma a ESP32: {e}")

        except Exception as e:
            print(f"Error en vigilante de alarmas: {e}")

        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app: FastAPI):
    mongo_uri = os.getenv("MONGO_URI", "mongodb://mongo:27017/bmo_db")
    client = AsyncIOMotorClient(mongo_uri)
    await init_beanie(database=client.get_default_database(), document_models=[Alarma])
    print("Conectado a MongoDB y Beanie inicializado")

    tarea_alarmas = asyncio.create_task(vigilante_alarmas())
    yield
    tarea_alarmas.cancel()
    client.close()


app = FastAPI(lifespan=lifespan)
transcriber = AudioTranscriber(model_path="/app/model")


@app.get("/health")
def health_status():
    return {"Status": "Ok"}


async def procesar_audio_bytes(audio_bytes: bytes) -> dict:
    """Flujo compartido: Vosk (STT) -> DeepSeek + MongoDB."""
    text = transcriber.transcribe(audio_bytes)

    if not text or not text.strip():
        return {
            "text": "",
            "accion": "silencio",
            "mensaje": "",
        }

    resultado = await procesar_alarma(text)
    return {
        "text": text,
        **resultado,
    }


@app.post("/transcribe")
async def transcribe_audio(file: UploadFile = File(...)):
    audio_bytes = await file.read()

    try:
        resultado = await procesar_audio_bytes(audio_bytes)
    except AudioProcessingError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error procesando la petición: {str(e)}")

    return {
        "filename": file.filename,
        **resultado,
    }


def pcm_a_wav_bytes(
    pcm_data: bytes,
    sample_rate: int = 16000,
    channels: int = 1,
    sample_width: int = 2,
) -> bytes:
    """Convierte audio crudo PCM (de la ESP32) a un archivo WAV válido en RAM."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_data)
    return buffer.getvalue()


@app.websocket("/ws/audio")
async def websocket_audio(websocket: WebSocket):
    global esp32_websocket
    await websocket.accept()
    esp32_websocket = websocket
    audio_buffer = bytearray()

    try:
        while True:
            mensaje = await websocket.receive()

            if mensaje.get("type") == "websocket.disconnect":
                print("Cliente ESP32 desconectado limpiamente.")
                break

            if "bytes" in mensaje and mensaje["bytes"] is not None:
                audio_buffer.extend(mensaje["bytes"])

            elif "text" in mensaje and mensaje["text"] is not None:
                comando = mensaje["text"].strip()

                if comando == "FIN":
                    if not audio_buffer:
                        await websocket.send_json({"accion": "error", "mensaje": "Buffer vacío"})
                        continue

                    wav_bytes = pcm_a_wav_bytes(bytes(audio_buffer))
                    audio_buffer.clear()

                    try:
                        resultado = await procesar_audio_bytes(wav_bytes)
                        await websocket.send_json(resultado)

                        mensaje_voz = resultado.get("mensaje")
                        if mensaje_voz:
                            audio_tts = await texto_a_audio_bytes(mensaje_voz)
                            if audio_tts:
                                pcm_tts = audio_tts[44:] if audio_tts.startswith(b"RIFF") else audio_tts
                                await enviar_audio_a_esp32(websocket, pcm_tts)

                    except AudioProcessingError as e:
                        await websocket.send_json({"accion": "error", "mensaje": str(e)})
                    except Exception as e:
                        await websocket.send_json({"accion": "error", "mensaje": f"Error interno: {str(e)}"})

                elif comando == "CANCELAR":
                    audio_buffer.clear()

    except WebSocketDisconnect:
        print("Cliente ESP32 desconectado del WebSocket.")
    finally:
        if esp32_websocket is websocket:
            esp32_websocket = None


if __name__ == "__main__":
    print("Starting server...")
    parser = argparse.ArgumentParser(description="Iniciar servidor FastAPI")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Dirección IP del host")
    parser.add_argument("--port", type=int, default=8000, help="Puerto de escucha")
    parser.add_argument("--reload", action="store_true", help="Activar recarga automática")

    args = parser.parse_args()
    uvicorn.run("src.main:app", host=args.host, port=args.port, reload=args.reload)