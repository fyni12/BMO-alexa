FROM python:3.12-slim

ARG WHISPER_MODEL=base

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV WHISPER_MODEL=${WHISPER_MODEL}
ENV WHISPER_MODEL_DIR=/app/whisper-models
ENV WHISPER_COMPUTE_TYPE=int8

WORKDIR /app

# Instalamos ffmpeg y tzdata (necesario para ZoneInfo Europe/Madrid y audio)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade -r requirements.txt

# Pre-descargamos el modelo de faster-whisper en la imagen para arranque instantáneo y uso offline
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('${WHISPER_MODEL}', device='cpu', compute_type='int8', download_root='/app/whisper-models')"

COPY ./src ./src

EXPOSE 8000
CMD ["python", "-m", "src.main", "--host", "0.0.0.0", "--port", "8000"]
