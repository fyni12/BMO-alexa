import io
import os
import wave
import numpy as np
import sounddevice as sd
from src.transcriber import AudioTranscriber, AudioProcessingError

SAMPLE_RATE = 16000
CHANNELS = 1

# Por defecto en tu clase es "/app/model" (Docker). 
# En Windows, cambia "model" por la ruta local donde tengas descargado el modelo de Vosk.
MODEL_PATH = os.getenv("VOSK_MODEL_PATH", "src/model")


def grabar_audio_bytes() -> bytes:
    """Graba audio del micrófono hasta que pulses Enter y devuelve los bytes de un WAV."""
    input("\nPresiona [ENTER] para empezar a hablar (o Ctrl+C para salir)...")
    print("🎙️  Grabando... Presiona [ENTER] para detener.")

    fragmentos = []

    def callback(indata, frames, time, status):
        if status:
            print(f"⚠️ {status}")
        fragmentos.append(indata.copy())

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="int16", callback=callback):
        input()

    print("⏹️  Procesando audio...")

    if not fragmentos:
        return b""

    audio_np = np.concatenate(fragmentos, axis=0)

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)  # 2 bytes = 16 bits (int16)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(audio_np.tobytes())

    return buffer.getvalue()


def main():
    print(f"Cargando modelo Vosk desde '{MODEL_PATH}'...")
    transcriber = AudioTranscriber(model_path=MODEL_PATH, sample_rate=SAMPLE_RATE)
    print("=== Test de transcripción por micrófono ===")

    try:
        while True:
            audio_bytes = grabar_audio_bytes()
            if not audio_bytes:
                continue

            try:
                text = transcriber.transcribe(audio_bytes)
            except AudioProcessingError as e:
                print(f"❌ Error procesando audio: {e}")
                continue

            if not text or not text.strip():
                print("🔇 (Silencio detectado)")
            else:
                print(f"📝 Transcripción: {text.strip()}")

    except KeyboardInterrupt:
        print("\nSaliendo...")


if __name__ == "__main__":
    main()