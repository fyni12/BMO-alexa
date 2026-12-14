import array
import io
import wave
import json
import subprocess
from vosk import Model, KaldiRecognizer, SetLogLevel


class AudioProcessingError(Exception):
    """Excepción lanzada cuando el audio está vacío o ffmpeg no puede decodificarlo."""
    pass


class AudioTranscriber:
    def __init__(self, model_path: str = "/app/model", sample_rate: int = 16000):
        SetLogLevel(-1)
        self.sample_rate = sample_rate
        self.model = Model(model_path)

    def _normalizar_pcm(self, pcm_data: bytes) -> bytes:
        """
        Normaliza el nivel de voz al ~80% del rango dinámico (16-bit) y atenúa
        el ruido de fondo muy bajo para mejorar la precisión de Vosk.
        """
        if len(pcm_data) < 2:
            return pcm_data

        # Asegurar longitud par (muestras de 2 bytes)
        if len(pcm_data) % 2 != 0:
            pcm_data = pcm_data[:-1]

        muestras = array.array("h")
        muestras.frombytes(pcm_data)
        if not muestras:
            return pcm_data

        pico = max(abs(min(muestras)), max(muestras))
        # Si es silencio puro o ruido eléctrico mínimo (< 150 sobre 32768), no amplificar
        if pico < 150:
            return b"\x00" * len(pcm_data)

        # Limitar la ganancia máxima a 8x para no disparar el ruido ambiente
        objetivo = 26000.0  # ~80% de 32767
        ganancia = min(objetivo / pico, 8.0)

        # Solo procesar si hace falta subir o bajar significativamente el volumen
        if 0.85 <= ganancia <= 1.15:
            return pcm_data

        umbral_ruido = int(pico * 0.04)
        for i, m in enumerate(muestras):
            if abs(m) < umbral_ruido:
                muestras[i] = 0
            else:
                val = int(m * ganancia)
                if val > 32767:
                    val = 32767
                elif val < -32768:
                    val = -32768
                muestras[i] = val

        return muestras.tobytes()

    def _convert_to_pcm(self, audio_bytes: bytes) -> bytes:
        """Extrae PCM directamente si ya es WAV 16kHz mono, o usa ffmpeg para otros formatos."""
        # Fast-path nativo sin ffmpeg para archivos WAV 16kHz 16-bit mono
        if audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
            try:
                with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                    if (
                        wf.getnchannels() == 1
                        and wf.getsampwidth() == 2
                        and wf.getframerate() == self.sample_rate
                    ):
                        return wf.readframes(wf.getnframes())
            except wave.Error:
                pass

        # Fallback con ffmpeg para mp3, m4a, ogg, webm, etc.
        try:
            process = subprocess.Popen(
                [
                    "ffmpeg",
                    "-loglevel", "quiet",
                    "-i", "pipe:0",
                    "-ar", str(self.sample_rate),
                    "-ac", "1",
                    "-f", "s16le",
                    "pipe:1",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            pcm_data, _ = process.communicate(input=audio_bytes, timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise AudioProcessingError("Tiempo de espera agotado convirtiendo el audio con ffmpeg.")
        except FileNotFoundError:
            raise AudioProcessingError("ffmpeg no está instalado y el audio no es WAV 16kHz mono.")

        if process.returncode != 0 or not pcm_data:
            raise AudioProcessingError("No se pudo procesar el formato de audio recibido.")

        return pcm_data

    def transcribe(self, audio_bytes: bytes) -> str:
        """Recibe bytes de audio y devuelve el texto transcrito en español."""
        if not audio_bytes:
            raise AudioProcessingError("El archivo de audio está vacío.")

        pcm_data = self._convert_to_pcm(audio_bytes)
        pcm_data = self._normalizar_pcm(pcm_data)

        recognizer = KaldiRecognizer(self.model, self.sample_rate)
        # Procesar en bloques de 4000 bytes (~125 ms) mejora la segmentación interna de Kaldi
        for i in range(0, len(pcm_data), 4000):
            recognizer.AcceptWaveform(pcm_data[i : i + 4000])

        result = json.loads(recognizer.FinalResult())
        return result.get("text", "").strip()