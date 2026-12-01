import os
import argparse
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, File, HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from beanie import init_beanie
import uvicorn

from src.transcriber import AudioTranscriber, AudioProcessingError
from src.services import procesar_alarma
from src.models import Alarma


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


@app.post("/transcribe")
async def transcribe_audio(file: UploadFile = File(...)):
    audio_bytes = await file.read()

    try:
        text = transcriber.transcribe(audio_bytes)
    except AudioProcessingError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not text or not text.strip():
        return {
            "filename": file.filename,
            "text": "",
            "accion": "silencio",
            "mensaje": "",
        }

    try:
        resultado = await procesar_alarma(text)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error procesando la petición: {str(e)}")

    return {
        "filename": file.filename,
        "text": text,
        **resultado,
    }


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