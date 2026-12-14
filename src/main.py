import os
import argparse
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, File, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from motor.motor_asyncio import AsyncIOMotorClient
from beanie import init_beanie
import uvicorn
import io
import wave

from src.transcriber import AudioTranscriber, AudioProcessingError
from src.services import procesar_alarma, formatear_hora_hablada
from src.models import Alarma
from src.tts import texto_a_audio_bytes, generar_tono_alarma_pcm
from src.homeassistant import HomeAssistantError, listar_dispositivos

esp32_websocket: WebSocket | None = None
esp32_ws_lock = asyncio.Lock()
MAX_AUDIO_BUFFER_BYTES = 10 * 1024 * 1024  # 10 MB (~5.5 min de PCM 16kHz 16-bit mono)


async def enviar_audio_a_esp32(ws: WebSocket, pcm_bytes: bytes):
    """Envía audio PCM crudo (24kHz 16-bit mono) en bloques de 4KB a la ESP32."""
    chunk_size = 4096
    for i in range(0, len(pcm_bytes), chunk_size):
        await ws.send_bytes(pcm_bytes[i:i + chunk_size])
    await ws.send_text("FIN_AUDIO")


async def vigilante_alarmas():
    """Bucle en segundo plano que dispara las alarmas cuando llega su hora."""
    try:
        tono_pcm = await asyncio.to_thread(generar_tono_alarma_pcm)
    except Exception as e:
        print(f"Error generando tono de alarma con ffmpeg: {e}")
        tono_pcm = b""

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

                ws = esp32_websocket
                print(f"¡SONANDO ALARMA! ({ahora_hhmm}) -> {alarma.hora} - {alarma.etiqueta} | WS: {ws is not None}")

                if ws is not None:
                    try:
                        hora_hablada = formatear_hora_hablada(alarma.hora)
                        if alarma.etiqueta and alarma.etiqueta.strip().lower() != "alarma":
                            frase = f"Son {hora_hablada}. Alarma de {alarma.etiqueta}."
                        else:
                            frase = f"Son {hora_hablada}. Suena tu alarma."
                        async with esp32_ws_lock:
                            await ws.send_json({
                                "accion": "sonar_alarma",
                                "mensaje": frase,
                                "datos": {"hora": alarma.hora, "etiqueta": alarma.etiqueta},
                            })

                            if tono_pcm:
                                silencio = b"\x00" * 24000  # 0.5s de pausa entre repeticiones
                                audio_completo = (tono_pcm + silencio) * 3  # Melodía instrumental 3 veces (~26s)
                                await enviar_audio_a_esp32(ws, audio_completo)
                            else:
                                await ws.send_text("FIN_AUDIO")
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
    try:
        yield
    finally:
        tarea_alarmas.cancel()
        try:
            await tarea_alarmas
        except asyncio.CancelledError:
            pass
        client.close()


app = FastAPI(lifespan=lifespan)
transcriber = AudioTranscriber(
    model_size=os.getenv("WHISPER_MODEL", "base"),
    download_root=os.getenv("WHISPER_MODEL_DIR") or None,
)


@app.get("/health")
def health_status():
    return {"Status": "Ok"}


class ComandoRequest(BaseModel):
    texto: str


@app.post("/comando")
async def ejecutar_comando_texto(payload: ComandoRequest):
    """Envía un comando en texto directo a BMO (DeepSeek + MongoDB + Home Assistant) sin usar audio."""
    texto = (payload.texto or "").strip()
    if not texto:
        raise HTTPException(status_code=400, detail="El campo 'texto' no puede estar vacío.")
    try:
        resultado = await procesar_alarma(texto)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error procesando el comando: {str(e)}")
    return {"text": texto, **resultado}


@app.get("/domotica/dispositivos")
async def obtener_dispositivos_domotica():
    """Lista los dispositivos de domótica (luces, enchufes, clima) detectados en Home Assistant."""
    try:
        dispositivos = await listar_dispositivos()
    except HomeAssistantError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return {
        "conectado": True,
        "total": len(dispositivos),
        "dispositivos": dispositivos,
    }


async def procesar_audio_bytes(audio_bytes: bytes) -> dict:
    """Flujo compartido: faster-whisper (STT) -> DeepSeek + MongoDB."""
    text = await asyncio.to_thread(transcriber.transcribe, audio_bytes)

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
                if len(audio_buffer) + len(mensaje["bytes"]) > MAX_AUDIO_BUFFER_BYTES:
                    audio_buffer.clear()
                    async with esp32_ws_lock:
                        await websocket.send_json({
                            "accion": "error",
                            "mensaje": "El audio enviado supera el tamaño máximo permitido.",
                        })
                    continue
                audio_buffer.extend(mensaje["bytes"])

            elif "text" in mensaje and mensaje["text"] is not None:
                comando = mensaje["text"].strip()

                if comando == "FIN":
                    if not audio_buffer:
                        async with esp32_ws_lock:
                            await websocket.send_json({"accion": "error", "mensaje": "Buffer vacío"})
                        continue

                    wav_bytes = pcm_a_wav_bytes(bytes(audio_buffer))
                    audio_buffer.clear()

                    try:
                        resultado = await procesar_audio_bytes(wav_bytes)
                    except AudioProcessingError as e:
                        async with esp32_ws_lock:
                            await websocket.send_json({"accion": "error", "mensaje": str(e)})
                        continue
                    except Exception as e:
                        async with esp32_ws_lock:
                            await websocket.send_json({"accion": "error", "mensaje": f"Error interno: {str(e)}"})
                        continue

                    mensaje_voz = resultado.get("mensaje")
                    pcm_tts = b""
                    if mensaje_voz:
                        try:
                            pcm_tts = await texto_a_audio_bytes(mensaje_voz)
                        except Exception as e:
                            print(f"Error generando TTS para ESP32: {e}")

                    async with esp32_ws_lock:
                        await websocket.send_json(resultado)
                        if mensaje_voz:
                            if pcm_tts:
                                await enviar_audio_a_esp32(websocket, pcm_tts)
                            else:
                                await websocket.send_text("FIN_AUDIO")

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