import io
import os
import re
import subprocess
import threading
import wave
import numpy as np
from faster_whisper import WhisperModel


class AudioProcessingError(Exception):
    """Excepción lanzada cuando el audio está vacío o ffmpeg no puede decodificarlo."""
    pass


# Frases típicas que Whisper alucina sobre ruido de fondo o silencios en español
_HALLUCINATION_PATTERNS = [
    re.compile(r"^subt[ií]tulos\s+realizados\s+por.*$", re.IGNORECASE),
    re.compile(r"^gracias\s+por\s+ver.*$", re.IGNORECASE),
    re.compile(r"^[¡!]?\s*suscr[ií]bete.*$", re.IGNORECASE),
    re.compile(r"^amara\.org.*$", re.IGNORECASE),
    re.compile(r"^[\[\(]?\s*(m[uú]sica|aplausos|silencio|risas)\s*[\]\)]?\.?$", re.IGNORECASE),
    re.compile(r"^[.,!?\s…-]+$"),
]

# Prompt inicial para guiar a Whisper hacia español de España y el dominio de BMO
_DEFAULT_INITIAL_PROMPT = (
    "BMO, pon una alarma a las ocho y media para clase. "
    "¿Qué alarmas tengo activas? Borra la alarma de las siete. "
    "Enciende la luz del salón. Apaga la luz de la cocina. "
    "Apaga todas las luces. Pon el termostato a veintidós grados. ¿Qué hora es?"
)


def _es_alucinacion(texto: str) -> bool:
    limpio = texto.strip()
    if not limpio:
        return True
    return any(p.match(limpio) for p in _HALLUCINATION_PATTERNS)


class AudioTranscriber:
    def __init__(
        self,
        model_size: str | None = None,
        sample_rate: int = 16000,
        compute_type: str | None = None,
        download_root: str | None = None,
        beam_size: int | None = None,
    ):
        self.sample_rate = sample_rate
        self.model_size = model_size or os.getenv("WHISPER_MODEL", "base")
        self.compute_type = compute_type or os.getenv("WHISPER_COMPUTE_TYPE", "int8")
        self.download_root = download_root or os.getenv("WHISPER_MODEL_DIR") or None
        self.beam_size = beam_size or int(os.getenv("WHISPER_BEAM_SIZE", "3"))
        self.cpu_threads = int(os.getenv("WHISPER_CPU_THREADS", "0"))
        self._lock = threading.Lock()

        self.model = WhisperModel(
            self.model_size,
            device="cpu",
            compute_type=self.compute_type,
            cpu_threads=self.cpu_threads,
            download_root=self.download_root,
        )

    def _es_wav_silencio(self, audio_bytes: bytes) -> bool:
        """Detección rápida de silencio en WAV 16kHz 16-bit mono (ruta ESP32)."""
        if audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
            return False
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                if (
                    wf.getnchannels() == 1
                    and wf.getsampwidth() == 2
                    and wf.getframerate() == self.sample_rate
                ):
                    frames = wf.readframes(wf.getnframes())
                    if len(frames) < int(self.sample_rate * 0.15) * 2:
                        return True
                    muestras = np.frombuffer(frames, dtype=np.int16).astype(np.float32)
                    # Eliminar posible DC offset de micrófonos I2S antes de medir energía
                    muestras -= np.mean(muestras)
                    rms = float(np.sqrt(np.mean(muestras * muestras)))
                    return rms < 90.0
        except wave.Error:
            return False
        return False

    def _preprocess_to_float32(self, audio_bytes: bytes) -> np.ndarray:
        """
        Decodifica cualquier formato de audio a 16kHz mono float32 aplicando
        limpieza vocal para micrófonos pequeños (ESP32 I2S):
        - highpass 85Hz: elimina DC offset y golpes/zumbidos graves
        - lowpass 7500Hz: elimina ruido de alta frecuencia
        - afftdn: reducción suave de ruido estacionario sin dañar consonantes
        - dynaudnorm: normalización dinámica con ganancia máxima controlada
        """
        filtros = (
            "highpass=f=85,"
            "lowpass=f=7500,"
            "afftdn=nf=-25,"
            "dynaudnorm=f=150:g=15:p=0.9:m=6"
        )
        try:
            process = subprocess.Popen(
                [
                    "ffmpeg",
                    "-loglevel", "error",
                    "-i", "pipe:0",
                    "-af", filtros,
                    "-ar", str(self.sample_rate),
                    "-ac", "1",
                    "-f", "f32le",
                    "pipe:1",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            pcm_bytes, _ = process.communicate(input=audio_bytes, timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise AudioProcessingError("Tiempo de espera agotado convirtiendo el audio con ffmpeg.")
        except FileNotFoundError:
            raise AudioProcessingError("ffmpeg no está instalado y es necesario para procesar el audio.")

        if process.returncode != 0 or not pcm_bytes:
            raise AudioProcessingError("No se pudo procesar el formato de audio recibido.")

        # Asegurar múltiplo de 4 bytes (float32)
        sobrante = len(pcm_bytes) % 4
        if sobrante:
            pcm_bytes = pcm_bytes[:-sobrante]

        return np.frombuffer(pcm_bytes, dtype=np.float32).copy()

    def transcribe(self, audio_bytes: bytes) -> str:
        """Recibe bytes de audio y devuelve el texto transcrito en español."""
        if not audio_bytes:
            raise AudioProcessingError("El archivo de audio está vacío.")

        if self._es_wav_silencio(audio_bytes):
            return ""

        audio_f32 = self._preprocess_to_float32(audio_bytes)
        if audio_f32.size < int(self.sample_rate * 0.15):
            return ""

        rms = float(np.sqrt(np.mean(audio_f32 * audio_f32)))
        if rms < 0.003:
            return ""

        with self._lock:
            segments, _info = self.model.transcribe(
                audio_f32,
                language="es",
                task="transcribe",
                beam_size=self.beam_size,
                best_of=self.beam_size,
                temperature=0.0,
                vad_filter=True,
                vad_parameters={
                    "min_silence_duration_ms": 400,
                    "speech_pad_ms": 250,
                    "threshold": 0.45,
                },
                condition_on_previous_text=False,
                no_speech_threshold=0.6,
                initial_prompt=_DEFAULT_INITIAL_PROMPT,
            )

            partes: list[str] = []
            for seg in segments:
                # Descartar segmentos con muy baja probabilidad de voz real
                if seg.no_speech_prob > 0.75 and seg.avg_logprob < -1.0:
                    continue
                texto_seg = seg.text.strip()
                if texto_seg and not _es_alucinacion(texto_seg):
                    partes.append(texto_seg)

        texto_final = " ".join(partes).strip()
        if _es_alucinacion(texto_final):
            return ""
        return texto_final
