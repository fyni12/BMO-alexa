import argparse
from fastapi import FastAPI
import uvicorn
import os
from src.services import procesar_alarma
from pydantic import BaseModel
from contextlib import asynccontextmanager
from motor.motor_asyncio import AsyncIOMotorClient
from src.models import Alarma
from beanie import init_beanie


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Al arrancar el servidor: conecta con MongoDB
    mongo_url = os.getenv("MONGO_URL", "mongodb://mongo:27017")
    db_name = os.getenv("DB_NAME", "bmo_db")

    client = AsyncIOMotorClient(mongo_url)
    await init_beanie(
        database=client[db_name],
        document_models=[Alarma],
    )
    print("Conectado a MongoDB y Beanie inicializado")

    yield  # Aquí el servidor ya está escuchando peticiones

    # 2. Al apagar el servidor: cierra la conexión
    client.close()
    

app = FastAPI(title="Servidor BMO", lifespan=lifespan)

class AlarmaRequest(BaseModel):
    texto: str

class crearAlarmaDirecta(BaseModel):
    hora: str
    etiqueta: str


@app.get("/")
def root():
    return {"message": "Servidor BMO activo.", "docs": "/docs"}

@app.get("/health")
def health_status():
    return {"Status": "Ok"}

@app.post("/alarma")
async def ejecutar_alarma(peticion: AlarmaRequest):
    return await procesar_alarma(peticion.texto)

@app.get("/alarmas")
async def obtener_alarmas():
    return await Alarma.find_all().to_list()

@app.post("/alarmas")
async def crear_alarma_manual(datos: crearAlarmaDirecta):
    nueva = Alarma(hora = datos.hora, etiqueta = datos.etiqueta)
    await nueva.insert()
    return nueva

@app.delete("/alarmas/{hora}")
async def borrar_alarma_manual(hora: str):
    alarma = await Alarma.find_one(Alarma.hora == hora)
    if alarma:
        await alarma.delete()
        return {"message": f"Alarma a las {hora} eliminada."}
    else:
        return {"message": f"No se encontró ninguna alarma a las {hora}."}  


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Iniciar servidor FastAPI")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Dirección IP del host (ej. 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="Puerto de escucha (ej. 8000)")
    parser.add_argument("--reload", action="store_true", help="Activar recarga automática en desarrollo")

    args = parser.parse_args()

    uvicorn.run("src.main:app", host=args.host, port=args.port, reload=args.reload)