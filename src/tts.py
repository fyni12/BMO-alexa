import asyncio
import io
import re
import numpy as np
import edge_tts

# Parámetros para la configuración de la voz de BMO
VOZ_BMO = "es-ES-ElviraNeural"
PITCH_BMO = "+18Hz"
RATE_BMO = "+5%"

_URL_RE = re.compile(r"https?://\S+")
_MARKDOWN_RE = re.compile(r"[*_`#~>|]+")
_BULLET_RE = re.compile(r"(?m)^\s*[-•]\s+")
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002700-\U000027BF"
    "\U00002600-\U000026FF"
    "]+",
    flags=re.UNICODE,
)
_ESPACIOS_RE = re.compile(r"\s+")


def limpiar_texto_tts(texto: str) -> str:
    """Limpia Markdown, emojis y símbolos que suenan mal al sintetizar voz."""
    limpio = _URL_RE.sub("", texto)
    limpio = _BULLET_RE.sub("", limpio)
    limpio = _MARKDOWN_RE.sub("", limpio)
    limpio = _EMOJI_RE.sub("", limpio)
    limpio = limpio.replace("\n", ". ")
    limpio = _ESPACIOS_RE.sub(" ", limpio).strip()
    return limpio


async def _descargar_tts_mp3(texto: str) -> bytes:
    communicate = edge_tts.Communicate(
        text=texto,
        voice=VOZ_BMO,
        pitch=PITCH_BMO,
        rate=RATE_BMO,
    )

    mp3_buffer = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            mp3_buffer.write(chunk["data"])
    return mp3_buffer.getvalue()


async def texto_a_audio_bytes(texto: str) -> bytes:
    """
    Convierte una frase de texto en bytes de audio PCM crudo (16-bit signed LE,
    mono, 24kHz) ecualizado y comprimido para altavoces pequeños con ffmpeg.
    """
    texto_limpio = limpiar_texto_tts(texto or "")
    if not texto_limpio:
        return b""

    mp3_bytes = await asyncio.wait_for(_descargar_tts_mp3(texto_limpio), timeout=20.0)
    if not mp3_bytes:
        return b""

    # Cadena de audio: filtro paso alto + compresor vocal + realce de claridad + limitador
    filtros_audio = (
        "highpass=f=180,"
        "acompressor=threshold=-18dB:ratio=3:attack=10:release=100:makeup=4dB,"
        "equalizer=f=3000:t=q:w=1.5:g=4,"
        "alimiter=limit=0.95"
    )

    proceso = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-i", "pipe:0",
        "-af", filtros_audio,
        "-ar", "24000",
        "-ac", "1",
        "-f", "s16le",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )

    try:
        stdout, _ = await asyncio.wait_for(
            proceso.communicate(input=mp3_bytes),
            timeout=20.0,
        )
    except asyncio.TimeoutError:
        proceso.kill()
        await proceso.communicate()
        raise RuntimeError("Timeout ejecutando ffmpeg para convertir audio TTS.")

    if proceso.returncode != 0:
        raise RuntimeError(f"ffmpeg falló convirtiendo TTS (código {proceso.returncode}).")

    return stdout


def _midi_a_hz(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def _filtro_fft(senal: np.ndarray, sr: int, low_hz: float | None = None, high_hz: float | None = None) -> np.ndarray:
    """Filtro paso banda / paso alto / paso bajo suave en el dominio de la frecuencia."""
    n = len(senal)
    if n == 0:
        return senal
    espectro = np.fft.rfft(senal)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    ganancia = np.ones_like(freqs)
    if low_hz is not None and low_hz > 0:
        ganancia *= 1.0 / np.sqrt(1.0 + (low_hz / np.maximum(freqs, 1e-6)) ** 6)
    if high_hz is not None and high_hz > 0:
        ganancia *= 1.0 / np.sqrt(1.0 + (freqs / high_hz) ** 6)
    return np.fft.irfft(espectro * ganancia, n=n)


def _sintetizar_cowbell_808(freq: float, dur: float, sr: int, acento: float = 1.0) -> np.ndarray:
    """Sintetiza el icónico cencerro TR-808 de Drift Phonk (dos ondas cuadradas en relación 1:1.4815)."""
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float64) / sr

    # Dos osciladores cuadrados ligeramente desafinados (clásico ratio 800/540 del TR-808)
    osc1 = np.sign(np.sin(2.0 * np.pi * freq * t))
    osc2 = np.sign(np.sin(2.0 * np.pi * (freq * 1.4815) * t))
    crudo = 0.62 * osc1 + 0.38 * osc2

    # Transitorio metálico inicial + cuerpo resonante con decaimiento exponencial
    env_ataque = np.exp(-t / 0.007)
    env_cuerpo = np.exp(-t / 0.11)
    env_ataque_suave = np.minimum(t / 0.002, 1.0)
    senal = crudo * (0.48 * env_ataque + 0.85 * env_cuerpo) * env_ataque_suave

    # Filtro paso banda centrado alrededor de la fundamental y su parcial metálico
    filtrada = _filtro_fft(senal, sr, low_hz=max(freq * 0.72, 180.0), high_hz=min(freq * 2.6, sr * 0.45))

    # Saturación agresiva estilo Phonk para que corte fuerte en altavoces pequeños
    saturada = np.tanh(filtrada * (2.6 * acento)) * 0.9
    return saturada


def _sintetizar_kick_phonk(sr: int) -> np.ndarray:
    """Bombo Phonk contundente con caída rápida de pitch y clic de ataque."""
    dur = 0.22
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float64) / sr

    freq_inst = 46.0 + 135.0 * np.exp(-t / 0.022)
    fase = 2.0 * np.pi * np.cumsum(freq_inst) / sr
    cuerpo = np.sin(fase) * np.exp(-t / 0.085)

    # Clic de pegada en los primeros 6 ms para presencia en altavoces pequeños
    clic = np.sin(2.0 * np.pi * 1200.0 * t) * np.exp(-t / 0.003) * 0.45
    kick = np.tanh((cuerpo * 1.8 + clic) * 1.9)
    return kick * 0.95


def _sintetizar_808_bass(freq: float, dur: float, sr: int, slide_ratio: float = 1.0) -> np.ndarray:
    """Bajo 808 distorsionado estilo Drift Phonk con armónicos ricos audibles en cualquier altavoz."""
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float64) / sr

    # Ligero golpe de pitch inicial + slide opcional
    freq_slide = freq * (1.0 + (slide_ratio - 1.0) * np.clip(t / max(dur * 0.45, 0.05), 0.0, 1.0))
    freq_inst = freq_slide * (1.0 + 0.6 * np.exp(-t / 0.015))
    fase = 2.0 * np.pi * np.cumsum(freq_inst) / sr

    # Fundamental + 2º armónico para que retumbe incluso en el altavoz del ESP32
    onda = np.sin(fase) + 0.45 * np.sin(2.0 * fase + 0.3)
    env = np.minimum(t / 0.005, 1.0) * np.exp(-t / max(dur * 0.9, 0.12))
    # Fade-out final de 15 ms para evitar clics
    fade_n = min(int(0.015 * sr), n)
    if fade_n > 0:
        env[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)

    # Distorsión asimétrica estilo tape/overdrive Phonk
    distorsionado = np.tanh((onda * env) * 3.8 + 0.12 * (onda * env) ** 2)
    return _filtro_fft(distorsionado, sr, low_hz=42.0, high_hz=900.0)


def _sintetizar_snare_phonk(sr: int, rng: np.random.Generator, pitch_mult: float = 1.0) -> np.ndarray:
    """Caja + clap crujiente estilo Memphis Phonk."""
    dur = 0.19
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float64) / sr

    # Cuerpo tonal con caída de frecuencia
    freq_body = (185.0 + 140.0 * np.exp(-t / 0.012)) * pitch_mult
    fase = 2.0 * np.pi * np.cumsum(freq_body) / sr
    cuerpo = np.sin(fase) * np.exp(-t / 0.045) * 0.7

    # Ruido crujiente de bordona + doble golpe tipo clap
    ruido = rng.standard_normal(n)
    ruido_filt = _filtro_fft(ruido, sr, low_hz=900.0, high_hz=8500.0)
    env_clap = np.exp(-t / 0.055) + 0.55 * np.exp(-np.maximum(t - 0.012, 0.0) / 0.045) * (t >= 0.012)
    bordona = ruido_filt * env_clap * 0.75

    return np.tanh((cuerpo + bordona) * 1.9) * 0.85


def _sintetizar_hihat(sr: int, rng: np.random.Generator, abierto: bool = False) -> np.ndarray:
    """Hi-hat trap metálico y afilado."""
    dur = 0.16 if abierto else 0.048
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float64) / sr

    ruido = rng.standard_normal(n)
    metal = _filtro_fft(ruido, sr, low_hz=5500.0, high_hz=11200.0)
    env = np.exp(-t / (0.055 if abierto else 0.014))
    return metal * env * (0.45 if abierto else 0.38)


def _mezclar_en(buffer: np.ndarray, sonido: np.ndarray, inicio_sample: int, ganancia: float = 1.0) -> None:
    """Suma un sonido en el buffer principal respetando los límites."""
    if inicio_sample >= len(buffer) or len(sonido) == 0:
        return
    fin = min(len(buffer), inicio_sample + len(sonido))
    longitud = fin - inicio_sample
    if longitud > 0:
        buffer[inicio_sample:fin] += sonido[:longitud] * ganancia


def generar_tono_alarma_pcm() -> bytes:
    """
    Genera una canción épica de Drift Phonk (F# Frigio, 150 BPM, 9.6s)
    en formato PCM crudo (16-bit signed LE, mono, 24kHz) usando NumPy.
    """
    sr = 24000
    bpm = 150.0
    step_s = 60.0 / bpm / 4.0  # Semicorchea = 0.100s
    total_steps = 96           # 6 compases (2 intro/build + 4 drop épico) = 9.60s
    total_dur = total_steps * step_s
    total_samples = int(round(total_dur * sr))

    rng = np.random.default_rng(808)  # Semilla fija para sonido determinista

    pista_melodia = np.zeros(total_samples, dtype=np.float64)
    pista_bajo = np.zeros(total_samples, dtype=np.float64)
    pista_bateria = np.zeros(total_samples, dtype=np.float64)
    pista_fx = np.zeros(total_samples, dtype=np.float64)
    sidechain = np.ones(total_samples, dtype=np.float64)

    # Pre-sintetizar percusión base
    kick = _sintetizar_kick_phonk(sr)
    snare = _sintetizar_snare_phonk(sr, rng)
    hat_cerrado = _sintetizar_hihat(sr, rng, abierto=False)
    hat_abierto = _sintetizar_hihat(sr, rng, abierto=True)

    # --- 1. MELODÍA DE CENCERRO 808 (F# Frigio) ---
    # Patrón principal (2 compases = 32 semicorcheas)
    riff_principal = [
        # Compás A
        (0, 78, 0.26, 1.15),   # F#5
        (3, 78, 0.24, 1.00),   # F#5
        (6, 79, 0.22, 1.10),   # G5 (tensión frigia)
        (8, 78, 0.22, 1.00),   # F#5
        (10, 74, 0.22, 0.95),  # D5
        (12, 73, 0.26, 1.15),  # C#5
        (14, 74, 0.20, 0.95),  # D5
        # Compás B
        (16, 78, 0.26, 1.15),  # F#5
        (19, 78, 0.24, 1.00),  # F#5
        (22, 81, 0.24, 1.20),  # A5 (salto épico)
        (24, 79, 0.22, 1.05),  # G5
        (26, 78, 0.22, 1.00),  # F#5
        (28, 74, 0.24, 1.05),  # D5
        (30, 73, 0.24, 1.10),  # C#5
    ]

    # Variación clímax final (compases 5 y 6, steps 64..95)
    riff_climax = [
        # Compás 5
        (0, 78, 0.22, 1.20),   # F#5
        (2, 79, 0.18, 1.05),   # G5
        (3, 81, 0.24, 1.25),   # A5
        (6, 79, 0.22, 1.10),   # G5
        (8, 78, 0.22, 1.15),   # F#5
        (10, 81, 0.22, 1.20),  # A5
        (12, 83, 0.26, 1.30),  # B5 (punto álgido)
        (14, 81, 0.22, 1.15),  # A5
        # Compás 6
        (16, 79, 0.24, 1.20),  # G5
        (18, 78, 0.20, 1.05),  # F#5
        (19, 81, 0.24, 1.25),  # A5
        (22, 79, 0.22, 1.15),  # G5
        (24, 78, 0.24, 1.15),  # F#5
        (26, 74, 0.22, 1.10),  # D5
        (28, 73, 0.24, 1.20),  # C#5
        (30, 78, 0.55, 1.35),  # F#5 final épico
    ]

    cache_cowbell: dict[tuple[int, float], np.ndarray] = {}

    def colocar_cowbell(step: float, midi: int, dur: float, ganancia: float, eco: float = 0.22) -> None:
        clave = (midi, round(dur, 2))
        if clave not in cache_cowbell:
            cache_cowbell[clave] = _sintetizar_cowbell_808(_midi_a_hz(midi), dur, sr)
        sonido = cache_cowbell[clave]
        pos = int(round(step * step_s * sr))
        _mezclar_en(pista_melodia, sonido, pos, ganancia)
        # Slapback / delay oscuro de semicorchea punteada (3 steps = 0.3s)
        if eco > 0:
            _mezclar_en(pista_melodia, sonido, pos + int(0.30 * sr), ganancia * eco)

    # Intro (compases 1-2): solo el riff hasta el paso 30, dejando silencio justo antes del drop
    for st, midi, dur, ac in riff_principal:
        if st <= 28:
            colocar_cowbell(st, midi, dur, 0.52 * ac, eco=0.28)

    # Drop Parte 1 (compases 3-4, steps 32..63)
    for st, midi, dur, ac in riff_principal:
        colocar_cowbell(32 + st, midi, dur, 0.62 * ac, eco=0.18)

    # Drop Clímax (compases 5-6, steps 64..95) + armonía sutil una octava abajo para más peso
    for st, midi, dur, ac in riff_climax:
        colocar_cowbell(64 + st, midi, dur, 0.68 * ac, eco=0.20)
        colocar_cowbell(64 + st, midi - 12, dur * 0.9, 0.24 * ac, eco=0.0)

    # --- 2. BUILD-UP ÉPICO (Compases 1-2: drone oscuro + riser + redoble de caja) ---
    n_build = int(3.10 * sr)
    t_build = np.arange(n_build, dtype=np.float64) / sr
    # Drone Reese oscuro en F#2 (92.5 Hz) con dos dientes de sierra desafinados
    f_drone = _midi_a_hz(42)
    saw1 = 2.0 * ((t_build * f_drone) % 1.0) - 1.0
    saw2 = 2.0 * ((t_build * (f_drone * 1.008)) % 1.0) - 1.0
    drone = _filtro_fft(0.5 * (saw1 + saw2), sr, low_hz=70.0, high_hz=480.0)
    drone *= (t_build / 3.10) ** 1.6 * 0.38
    _mezclar_en(pista_fx, drone, 0, 1.0)

    # Riser de ruido ascendente en el compás 2 (1.6s -> 3.10s)
    n_riser = int(1.50 * sr)
    t_riser = np.arange(n_riser, dtype=np.float64) / sr
    ruido_riser = _filtro_fft(rng.standard_normal(n_riser), sr, low_hz=600.0, high_hz=6500.0)
    sweep_tonal = np.sin(2.0 * np.pi * np.cumsum(220.0 + 1400.0 * (t_riser / 1.50) ** 2) / sr)
    riser = (ruido_riser * 0.35 + sweep_tonal * 0.18) * (t_riser / 1.50) ** 2.0
    _mezclar_en(pista_fx, riser, int(1.60 * sr), 0.75)

    # Redoble trap acelerado antes del drop (steps 20..30.5)
    redoble_steps = [20.0, 22.0, 24.0, 25.0, 26.0, 27.0, 28.0, 28.5, 29.0, 29.5, 30.0, 30.5]
    for idx, st in enumerate(redoble_steps):
        progreso = idx / max(len(redoble_steps) - 1, 1)
        sn_roll = _sintetizar_snare_phonk(sr, rng, pitch_mult=0.95 + 0.35 * progreso)
        _mezclar_en(pista_bateria, sn_roll, int(round(st * step_s * sr)), 0.35 + 0.45 * progreso)

    # --- 3. IMPACTO / CRASH EN EL DROP (step 32) Y CLÍMAX (step 64) ---
    n_crash = int(1.2 * sr)
    t_crash = np.arange(n_crash, dtype=np.float64) / sr
    crash = _filtro_fft(rng.standard_normal(n_crash), sr, low_hz=1800.0, high_hz=10500.0) * np.exp(-t_crash / 0.35)
    _mezclar_en(pista_fx, crash, int(32 * step_s * sr), 0.50)
    _mezclar_en(pista_fx, crash, int(64 * step_s * sr), 0.42)

    # --- 4. BAJO 808 DISTORSIONADO (Compases 3-6) ---
    linea_808 = [
        # Compás 3 (steps 32..47)
        (32, 30, 0.58, 1.0),   # F#1
        (38, 30, 0.38, 1.0),   # F#1
        (42, 31, 0.38, 1.0),   # G1
        (46, 42, 0.22, 1.0),   # F#2 (golpe octava arriba)
        # Compás 4 (steps 48..63)
        (48, 38, 0.58, 1.0),   # D2
        (54, 38, 0.38, 1.0),   # D2
        (58, 37, 0.38, 1.0),   # C#2
        (62, 37, 0.22, 0.75),  # C#2 slide descendente
        # Compás 5 (steps 64..79)
        (64, 30, 0.28, 1.0),   # F#1
        (67, 30, 0.28, 1.0),   # F#1
        (70, 30, 0.38, 1.0),   # F#1
        (74, 31, 0.38, 1.0),   # G1
        (78, 33, 0.22, 1.0),   # A1
        # Compás 6 (steps 80..95)
        (80, 38, 0.58, 1.0),   # D2
        (86, 37, 0.38, 1.0),   # C#2
        (90, 31, 0.20, 1.0),   # G1
        (92, 30, 0.42, 1.0),   # F#1 remate final
    ]
    for st, midi, dur, slide in linea_808:
        nota_808 = _sintetizar_808_bass(_midi_a_hz(midi), dur, sr, slide_ratio=slide)
        _mezclar_en(pista_bajo, nota_808, int(round(st * step_s * sr)), 0.85)

    # --- 5. BATERÍA PHONK (Compases 3-6) ---
    duck_len = int(0.095 * sr)
    duck_env = 1.0 - 0.55 * np.exp(-np.arange(duck_len, dtype=np.float64) / (0.032 * sr))

    for compas in range(2, 6):
        base = compas * 16

        # Kicks con patrón sincopado (extra punch en clímax)
        kicks_compas = [0, 6, 10]
        if compas == 4:
            kicks_compas = [0, 3, 6, 10, 14]
        elif compas == 5:
            kicks_compas = [0, 6, 10, 12]

        for k in kicks_compas:
            pos = int(round((base + k) * step_s * sr))
            _mezclar_en(pista_bateria, kick, pos, 1.0)
            # Sidechain ducking para que la mezcla bombee con cada bombo
            fin_d = min(total_samples, pos + duck_len)
            sidechain[pos:fin_d] = np.minimum(sidechain[pos:fin_d], duck_env[: fin_d - pos])

        # Snares en tiempos 2 y 4 (steps 4 y 12)
        for s in (4, 12):
            if compas == 5 and s == 12:
                # Remate doble en el último tiempo
                _mezclar_en(pista_bateria, snare, int(round((base + 12) * step_s * sr)), 1.05)
            else:
                _mezclar_en(pista_bateria, snare, int(round((base + s) * step_s * sr)), 0.92)

        # Hi-hats en corcheas + rellenos en semicorcheas + redobles trap de fusas (32nd)
        for h in range(0, 16, 2):
            vel = 0.72 if h % 4 == 0 else 0.48
            sonido_h = hat_abierto if (h == 14 and compas in (2, 4)) else hat_cerrado
            _mezclar_en(pista_bateria, sonido_h, int(round((base + h) * step_s * sr)), vel)

        # Semicorcheas extra para groove agresivo
        for h in (7, 11, 15):
            if not (compas == 5 and h == 15):
                _mezclar_en(pista_bateria, hat_cerrado, int(round((base + h) * step_s * sr)), 0.36)

        # Redoble trap de fusas en compases 4 y 6
        if compas in (3, 5):
            for r in range(4):
                st_roll = base + 13.0 + r * 0.5
                _mezclar_en(pista_bateria, hat_cerrado, int(round(st_roll * step_s * sr)), 0.45 + 0.08 * r)

    # --- 6. MEZCLA Y MASTERING ESTILO DRIFT PHONK ---
    mezcla = (
        pista_bateria * 0.78
        + (pista_bajo * 0.58 + pista_melodia * 0.68 + pista_fx * 0.42) * sidechain
    )

    # Filtro paso alto suave (45 Hz) para no desperdiciar margen en subgraves inaudibles
    mezcla = _filtro_fft(mezcla, sr, low_hz=45.0, high_hz=11200.0)

    # Saturación maestra / compresión tipo cinta manteniendo pegada de transitorios
    mezcla = np.tanh(mezcla * 1.15)

    # Normalización a -0.5 dBFS
    pico = float(np.max(np.abs(mezcla)))
    if pico > 1e-6:
        mezcla = mezcla * (0.94 / pico)

    # Fade-out limpio en los últimos 45 ms para evitar clics
    fade_final = int(0.045 * sr)
    mezcla[-fade_final:] *= np.linspace(1.0, 0.0, fade_final)

    pcm_int16 = np.clip(np.round(mezcla * 32767.0), -32768, 32767).astype("<i2")
    return pcm_int16.tobytes()