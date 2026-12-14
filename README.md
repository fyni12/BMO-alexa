# BMO-Alexa

Backend del asistente de voz empotrado **BMO**, desarrollado con **FastAPI** y pensado para comunicarse con un dispositivo **ESP32** (aunque también expone endpoints HTTP). Permite transcribir voz en español de forma local, interpretar órdenes y conversaciones mediante **DeepSeek**, gestionar alarmas persistentes en **MongoDB** y devolver respuestas habladas y tonos de alarma en audio PCM crudo.

---

## Características principales

- **Reconocimiento de voz local (STT):** Transcripción en español mediante **faster-whisper** (modelo `base` en CPU con cuantización `int8`, VAD de Silero y preprocesado de audio con `ffmpeg`: filtro paso alto/bajo, reducción de ruido `afftdn` y normalización dinámica `dynaudnorm`).
- **Comprensión de lenguaje natural, memoria y herramientas:** Integración con **DeepSeek** (`deepseek-chat`) con memoria conversacional reciente (últimos 6 turnos con expiración a 5 minutos) y *function calling* para conversar o gestionar alarmas (`crear_alarma` por hora exacta o minutos relativos, `listar_alarmas`, `modificar_alarma`, `borrar_alarma` individual o masiva).
- **Persistencia en MongoDB:** Almacenamiento asíncrono de alarmas con **Motor** y **Beanie**.
- **Vigilante de alarmas en segundo plano:** Comprueba cada 5 segundos las alarmas activas (zona horaria `Europe/Madrid`) y, al llegar su hora, notifica a la ESP32 conectada y reproduce una melodía chiptune estilo BMO generada con `ffmpeg`.
- **Síntesis de voz (TTS) optimizada para altavoz pequeño:** Generación de voz con **edge-tts** (`es-ES-ElviraNeural`, tono `+18Hz`, velocidad `+5%`) procesada con filtros de `ffmpeg` (filtro paso alto, compresor, ecualizador y limitador) a PCM crudo de 24 kHz, 16-bit mono.
- **Comunicación en tiempo real por WebSocket:** Streaming de audio bidireccional entre el servidor y la ESP32 en `/ws/audio`.

---

## Estructura del proyecto

```text
BMO-alexa/
├── src/
│   ├── main.py             # Servidor FastAPI, lifespan, endpoints HTTP/WS y vigilante de alarmas
│   ├── transcriber.py      # Transcripción de audio con Vosk y conversión con ffmpeg
│   ├── deepseekClient.py   # Cliente asíncrono de DeepSeek y prompt del sistema de BMO
│   ├── tools.py            # Definición de herramientas (crear, listar y borrar alarmas)
│   ├── services.py         # Normalización de horas y lógica CRUD de alarmas
│   ├── models.py           # Modelo Beanie de Alarma (colección "alarmas")
│   ├── tts.py              # Síntesis de voz con edge-tts y generador de melodía chiptune
│   ├── test.py             # Script interactivo para probar Vosk con el micrófono local
│   └── model/              # Modelo local de Vosk en español
├── compose.yaml            # Orquestación Docker (API + MongoDB 7)
├── Dockerfile              # Imagen Python 3.12-slim con ffmpeg y modelo Vosk
├── requirements.txt        # Dependencias de Python
├── .env.example            # Plantilla de variables de entorno
└── README.md
```

---

## Librerías y tecnologías

- **fastapi**: Framework web para la creación de la API REST y WebSocket.
- **uvicorn**: Servidor ASGI para ejecutar FastAPI.
- **pydantic** / **pydantic-settings**: Validación de datos y configuración.
- **httpx**: Cliente HTTP asíncrono.
- **motor** / **beanie**: Driver asíncrono y ODM para MongoDB.
- **faster-whisper**: Motor de reconocimiento de voz offline en español basado en Whisper (CTranslate2).
- **openai**: SDK utilizado para conectar con la API de DeepSeek (`https://api.deepseek.com`).
- **edge-tts**: Síntesis de texto a voz neuronal.
- **python-multipart**: Soporte para subida de archivos de audio en `/transcribe`.
- **tzdata**: Datos de zonas horarias (`Europe/Madrid`).
- **ffmpeg** *(dependencia de sistema)*: Conversión de formatos de audio, ecualización TTS y generación del tono de alarma.

---

## Configuración de variables de entorno

Copia `.env.example` a `.env` y rellena los valores necesarios:

```env
HOST_PORT=8000
HOST_IP=0.0.0.0
DEEPSEEK_API_KEY=tu_api_key_de_deepseek
```

| Variable | Obligatoria | Valor por defecto | Descripción |
| --- | :---: | --- | --- |
| `DEEPSEEK_API_KEY` | Sí | — | Clave de API de DeepSeek. |
| `HOST_PORT` | No | `8000` | Puerto expuesto en el host al usar Docker Compose. |
| `HOST_IP` | No | — | IP del host (referencia para despliegue local). |
| `MONGO_URI` | No | `mongodb://mongo:27017/bmo_db` | URI de conexión a MongoDB. En ejecución local suele ser `mongodb://localhost:27017/bmo_db`. |
| `WHISPER_MODEL` | No | `base` | Modelo de `faster-whisper` (`tiny`, `base`, `small`, `medium`). |
| `WHISPER_MODEL_DIR` | No | `/app/whisper-models` | Carpeta donde se cachea/pre-descarga el modelo de Whisper. |

---

## Ejecución

### Docker (recomendado)

Levanta el contenedor de la API (`bmo-api`) junto con MongoDB (`bmo-mongo`) y su volumen persistente:

```bash
docker compose up -d --build
```

Otros comandos útiles:

```bash
# Ver logs de la API en tiempo real
docker logs -f bmo-api

# Consultar alarmas almacenadas en MongoDB
docker exec -it bmo-mongo mongosh --eval "db.getSiblingDB('bmo_db').alarmas.find().pretty()"

# Detener y eliminar contenedores (conservando los datos en el volumen)
docker compose down
```

### Local en Windows

Requisitos previos: **Python 3.12+**, **ffmpeg** accesible en el `PATH` y una instancia de **MongoDB** en ejecución.

1. Crear el entorno virtual:

```powershell
python -m venv .venv
```

2. Activar el entorno virtual:

```powershell
.\.venv\Scripts\Activate.ps1
```

3. Instalar dependencias:

```powershell
pip install -r requirements.txt
```

4. Definir las variables de entorno en la sesión (o cargarlas desde `.env`):

```powershell
$env:DEEPSEEK_API_KEY = "tu_api_key_de_deepseek"
$env:MONGO_URI = "mongodb://localhost:27017/bmo_db"
$env:VOSK_MODEL_PATH = "src/model"
```

5. Ejecutar la aplicación:

```powershell
python -m src.main --host 0.0.0.0 --port 8000
```

> Puedes añadir `--reload` durante el desarrollo para recargar automáticamente al editar el código.

---

## Endpoints y protocolo

### `GET /health`

Comprueba que el servidor está activo.

```json
{
  "Status": "Ok"
}
```

### `POST /transcribe`

Recibe un archivo de audio (`multipart/form-data`, campo `file`), lo transcribe con Vosk y ejecuta la acción correspondiente con DeepSeek y MongoDB.

Ejemplo de respuesta:

```json
{
  "filename": "orden.wav",
  "text": "pon una alarma a las ocho y media para clase",
  "accion": "crear_alarma",
  "mensaje": "Alarma programada a las 08:30 (Clase).",
  "datos": {
    "hora": "08:30",
    "etiqueta": "Clase"
  }
}
```

### `WS /ws/audio`

Canal WebSocket bidireccional para la **ESP32**:

- **Cliente -> Servidor:**
  - Tramas binarias con audio PCM crudo (`16 kHz`, `16-bit signed LE`, mono; límite máximo de `10 MB` por turno).
  - Mensaje de texto `"FIN"` para finalizar la grabación y procesar el audio acumulado.
  - Mensaje de texto `"CANCELAR"` para descartar el buffer actual.
- **Servidor -> Cliente:**
  - Mensaje JSON con la respuesta (`accion`, `mensaje`, `datos`, `text`).
  - Si existe `mensaje` de voz, envío del audio TTS en PCM crudo (`24 kHz`, `16-bit signed LE`, mono) en bloques de `4096` bytes seguido del texto `"FIN_AUDIO"`.
  - Cuando se dispara una alarma programada, el servidor envía un JSON con `"accion": "sonar_alarma"` seguido de la melodía en PCM crudo (`24 kHz`, `16-bit`, mono) y `"FIN_AUDIO"`.

---

## Prueba local de micrófono (Vosk)

Para probar únicamente la transcripción de voz desde el micrófono en tu equipo:

```powershell
pip install numpy sounddevice
python -m src.test
```

---

## Despliegue local y red para ESP32

### Linux (Ubuntu): Interfaz virtual Wi-Fi (`ap0`) en 2.4 GHz

La **ESP32-S3** únicamente soporta redes Wi-Fi en la banda de **2.4 GHz** y los puntos de acceso creados desde smartphones suelen activar aislamiento entre clientes (*AP Isolation*), bloqueando la comunicación local hacia el servidor. Para evitar ambas limitaciones sin perder conexión a internet en el portátil, se crea una interfaz virtual Wi-Fi (`ap0`) que comparte la conexión por NAT:

1. **Instalar `linux-wifi-hotspot` (solo la primera vez):**

```bash
sudo add-apt-repository ppa:lakinduakash/lwh -y
sudo apt update && sudo apt install linux-wifi-hotspot -y
```

2. **Conectar el portátil a una red Wi-Fi de 2.4 GHz** (canales `1` a `13`, ya que las tarjetas Intel usan el mismo canal de radio para el cliente y el punto de acceso virtual):

```bash
# Comprobar redes, bandas (24xx MHz vs 5xxx MHz) y canales disponibles
nmcli -f IN-USE,SSID,BSSID,CHAN,FREQ dev wifi list

# Si el portátil está en 5 GHz, fuerza la conexión al BSSID de 2.4 GHz de tu router
nmcli dev wifi connect "NOMBRE_TU_WIFI" bssid XX:XX:XX:XX:XX:XX
```

3. **Levantar el punto de acceso virtual `BMO_Net` en `10.42.0.1`** (mantener esta terminal abierta mientras se use BMO):

```bash
WIFI_IF=$(nmcli -t -f DEVICE,TYPE dev \vert{} grep ':wifi$' | cut -d: -f1 | head -n1)
sudo create_ap --freq-band 2.4 -g 10.42.0.1 "$WIFI_IF" "$WIFI_IF" "BMO_Net" "bmo12345"
```

4. **Levantar el backend y conectar la ESP32-S3:**

En otra terminal (con Docker Desktop iniciado):

```bash
cd ~/BMO-alexa && docker compose up -d
```

*(Si el puerto `8000` da conflicto con el servicio Docker del sistema tras reiniciar el equipo, detenlo con `docker --context default stop $(docker --context default ps -q --filter "publish=8000")` y vuelve a ejecutar `docker compose up -d`).*

5. **Apagar todo al terminar:**

- Pulsa `Ctrl + C` en la terminal de `create_ap` para apagar el punto de acceso `BMO_Net`.
- Detén los contenedores:

```bash
cd ~/BMO-alexa && docker compose down
```

- Desconecta el cable USB de la ESP32-S3.

6. **Configuración de `secrets.h` en el firmware de la ESP32:**

```cpp
#pragma once

#define WIFI_SSID "BMO_Net"
#define WIFI_PASSWORD "bmo12345"
#define WS_SERVER_URL "ws://10.42.0.1:8000/ws/audio"
```

### Windows: Apertura de puerto en Firewall

Para permitir que la ESP32 u otros dispositivos de la red local se conecten al servidor en Windows es necesario abrir el puerto `8000` en el firewall (ejecutar PowerShell como Administrador):

Abrir el puerto:

```powershell
New-NetFirewallRule -DisplayName "FastAPI Docker 8000" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow

# Restringir solo a una subred privada (opcional)
Set-NetFirewallRule -DisplayName "FastAPI Docker 8000" -RemoteAddress "192.168.137.0/24"
```

Cerrar el puerto:

```powershell
Remove-NetFirewallRule -DisplayName "FastAPI Docker 8000"
```

---

## Domótica con Home Assistant (sin hardware físico)

El archivo `compose.yaml` incluye un contenedor de **Home Assistant** preconfigurado en `homeassistant/configuration.yaml` con la integración `demo:` y dispositivos virtuales en español (`Luz del salón`, `Luz del dormitorio`, `Luz de la cocina`, `Enchufe de la tele`, `Enchufe del escritorio`, `Termostato del salón`, `Aire acondicionado` y `Termostato del dormitorio`).

### Puesta en marcha (una sola vez)

1. Levanta todos los servicios:
   ```bash
   docker compose up -d --build
   ```
2. Abre Home Assistant en tu navegador: `http://localhost:8123` y completa el usuario inicial.
3. Ve a tu perfil (esquina inferior izquierda) → pestaña **Seguridad** → **Tokens de acceso de larga duración** → **Crear token** (por ejemplo, `BMO`).
4. Copia el token en tu archivo `.env`:
   ```env
   HA_URL=http://homeassistant:8123
   HA_TOKEN=tu_token_largo_aqui
   ```
5. Reinicia la API para que cargue el token:
   ```bash
   docker compose up -d api
   ```

### Probar sin ESP32 (Swagger o `curl`)

- Ver todos los dispositivos detectados: `GET http://localhost:8000/domotica/dispositivos`
- Enviar comandos en texto directo: `POST http://localhost:8000/comando` (también disponible en `http://localhost:8000/docs`):
  ```bash
  curl -X POST http://localhost:8000/comando \
    -H "Content-Type: application/json" \
    -d '{"texto": "BMO, pon la luz del salón en rojo al 60 por ciento"}'
  ```
- Verás los cambios en tiempo real en el panel de Home Assistant (`http://localhost:8123`). Cuando compres bombillas reales y las añadas a Home Assistant, BMO las descubrirá automáticamente sin cambiar código.