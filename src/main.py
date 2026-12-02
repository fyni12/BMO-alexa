import os
import argparse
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
from src.tts import texto_a_audio_bytes


@asynccontextmanager
async def lifespan(app: FastAPI):
    mongo_uri = os.getenv("MONGO_URI", "mongodb://mongo:27017/bmo_db")
    client = AsyncIOMotorClient(mongo_uri)
    await init_beanie(database=client.get_default_database(), document_models=[Alarma])
    print("Conectado a MongoDB y Beanie inicializado")
    yield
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
    await websocket.accept()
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

                        # Si hay frase de respuesta (y no fue silencio), generamos y enviamos la voz en chunks
                        mensaje_voz = resultado.get("mensaje")
                        if mensaje_voz:
                            audio_tts = await texto_a_audio_bytes(mensaje_voz)
                            if audio_tts:
                                pcm_tts = audio_tts[44:] if audio_tts.startswith(b"RIFF") else audio_tts
                                chunk_size = 4096
                                for i in range(0, len(pcm_tts), chunk_size):
                                    await websocket.send_bytes(pcm_tts[i:i + chunk_size])
                                await websocket.send_text("FIN_AUDIO")

                    except AudioProcessingError as e:
                        await websocket.send_json({"accion": "error", "mensaje": str(e)})
                    except Exception as e:
                        await websocket.send_json({"accion": "error", "mensaje": f"Error interno: {str(e)}"})

                elif comando == "CANCELAR":
                    audio_buffer.clear()

    except WebSocketDisconnect:
        print("Cliente ESP32 desconectado del WebSocket.")


@app.get("/test")
async def test():
    print("se ha llamado a esta funcion de test")
    return {"Status": "Ok"}


if __name__ == "__main__":
    print("Starting server...")
    parser = argparse.ArgumentParser(description="Iniciar servidor FastAPI")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Dirección IP del host")
    parser.add_argument("--port", type=int, default=8000, help="Puerto de escucha")
    parser.add_argument("--reload", action="store_true", help="Activar recarga automática")

    args = parser.parse_args()
    uvicorn.run("src.main:app", host=args.host, port=args.port, reload=args.reload)