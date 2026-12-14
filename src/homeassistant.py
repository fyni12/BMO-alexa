import os
import re
import unicodedata
import httpx

DOMINIOS_SOPORTADOS = ("light", "switch", "climate")

_COLORES_ES: dict[str, list[int]] = {
    "rojo": [255, 30, 30],
    "roja": [255, 30, 30],
    "azul": [30, 90, 255],
    "celeste": [80, 180, 255],
    "verde": [40, 230, 70],
    "amarillo": [255, 220, 40],
    "amarilla": [255, 220, 40],
    "naranja": [255, 120, 20],
    "morado": [155, 50, 255],
    "morada": [155, 50, 255],
    "violeta": [155, 50, 255],
    "lila": [190, 120, 255],
    "rosa": [255, 80, 175],
    "fucsia": [255, 30, 150],
    "magenta": [255, 30, 180],
    "cian": [30, 235, 255],
    "turquesa": [40, 220, 200],
    "blanco": [255, 255, 255],
    "blanca": [255, 255, 255],
    "calido": [255, 195, 120],
    "calida": [255, 195, 120],
    "blanco calido": [255, 195, 120],
    "frio": [210, 235, 255],
    "fria": [210, 235, 255],
    "blanco frio": [210, 235, 255],
}

_MODOS_CLIMA_ES: dict[str, str] = {
    "calor": "heat",
    "calefaccion": "heat",
    "calentar": "heat",
    "heat": "heat",
    "frio": "cool",
    "enfriar": "cool",
    "aire": "cool",
    "cool": "cool",
    "auto": "auto",
    "automatico": "auto",
    "heat_cool": "heat_cool",
    "apagado": "off",
    "apagar": "off",
    "off": "off",
}

# Palabras genéricas que NO deben contar como coincidencia de habitación/dispositivo
_STOPWORDS_DISPOSITIVO = {
    "el", "la", "los", "las", "de", "del", "en", "un", "una", "mi", "mis", "al",
    "luz", "luces", "lampara", "lamparas", "bombilla", "bombillas", "foco", "focos",
    "light", "lights", "lamp", "bulb",
    "enchufe", "enchufes", "interruptor", "interruptores", "switch",
    "termostato", "clima", "climatizacion", "dispositivo", "dispositivos", "grupo",
}

# Sinónimos canónicos (español + inglés por si alguna entidad conserva nombre original de HA)
_SINONIMOS_TOKEN: dict[str, str] = {
    "salon": "salon",
    "sala": "salon",
    "comedor": "salon",
    "living": "salon",
    "ceiling": "salon",
    "techo": "salon",
    "dormitorio": "dormitorio",
    "habitacion": "dormitorio",
    "cuarto": "dormitorio",
    "pieza": "dormitorio",
    "cama": "dormitorio",
    "bed": "dormitorio",
    "bedroom": "dormitorio",
    "cocina": "cocina",
    "kitchen": "cocina",
    "bano": "bano",
    "aseo": "bano",
    "bathroom": "bano",
    "entrada": "entrada",
    "pasillo": "pasillo",
    "entrance": "entrada",
    "hall": "pasillo",
    "despacho": "despacho",
    "oficina": "despacho",
    "estudio": "despacho",
    "office": "despacho",
    "tele": "tele",
    "tv": "tele",
    "television": "tele",
    "escritorio": "escritorio",
    "pc": "escritorio",
    "ordenador": "escritorio",
    "mesa": "escritorio",
    "decorative": "escritorio",
    "aire": "aire",
    "acondicionado": "aire",
    "hvac": "aire",
    "calefaccion": "calefaccion",
    "heatpump": "salon",
    "ecobee": "dormitorio",
}

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


class HomeAssistantError(Exception):
    """Error controlado al comunicarse con Home Assistant."""


def normalizar_texto(texto: str) -> str:
    """Pasa a minúsculas, elimina tildes y espacios redundantes para comparar nombres."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto or "")
        if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"\s+", " ", sin_tildes.lower()).strip()


def _tokens_significativos(texto: str) -> set[str]:
    """Extrae tokens normalizados ignorando palabras genéricas y aplicando sinónimos."""
    norm = normalizar_texto(texto)
    crudos = re.findall(r"[a-z0-9]+", norm)
    tokens = set()
    for t in crudos:
        if t in _STOPWORDS_DISPOSITIVO:
            continue
        tokens.add(_SINONIMOS_TOKEN.get(t, t))
    return tokens


def resolver_color_rgb(color: str | None) -> list[int] | None:
    """Convierte un nombre de color en español o código hex (#RRGGBB) a [R, G, B]."""
    if not color or not isinstance(color, str):
        return None
    limpio = normalizar_texto(color)
    if limpio in _COLORES_ES:
        return _COLORES_ES[limpio]
    match_hex = _HEX_RE.match(color.strip())
    if match_hex:
        h = match_hex.group(1)
        return [int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)]
    for nombre, rgb in _COLORES_ES.items():
        if nombre in limpio:
            return rgb
    return None


def resolver_modo_clima(modo: str | None) -> str | None:
    if not modo or not isinstance(modo, str):
        return None
    return _MODOS_CLIMA_ES.get(normalizar_texto(modo))


def _ha_url() -> str:
    return os.getenv("HA_URL", "http://homeassistant:8123").rstrip("/")


def _ha_token() -> str:
    return os.getenv("HA_TOKEN", "").strip()


def esta_configurado() -> bool:
    return bool(_ha_token())


def _headers() -> dict[str, str]:
    token = _ha_token()
    if not token:
        raise HomeAssistantError(
            "Todavía no estoy conectado a Home Assistant. Falta configurar el token HA_TOKEN en el archivo .env."
        )
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }


def _formatear_entidad(raw: dict) -> dict | None:
    entity_id = raw.get("entity_id", "")
    if "." not in entity_id:
        return None
    dominio = entity_id.split(".", 1)[0]
    if dominio not in DOMINIOS_SOPORTADOS:
        return None

    attrs = raw.get("attributes") or {}
    nombre = attrs.get("friendly_name") or entity_id
    estado = raw.get("state", "unknown")
    miembros_grupo = attrs.get("entity_id")
    es_grupo = isinstance(miembros_grupo, list) and len(miembros_grupo) > 0

    item: dict = {
        "entity_id": entity_id,
        "dominio": dominio,
        "nombre": nombre,
        "estado": estado,
        "es_grupo": es_grupo,
    }
    if es_grupo:
        item["miembros"] = list(miembros_grupo)

    if dominio == "light":
        brightness = attrs.get("brightness")
        if isinstance(brightness, (int, float)):
            item["brillo_pct"] = max(0, min(100, round(brightness * 100 / 255)))
        rgb = attrs.get("rgb_color")
        if isinstance(rgb, (list, tuple)) and len(rgb) == 3:
            item["color_rgb"] = [int(c) for c in rgb]
    elif dominio == "climate":
        if attrs.get("current_temperature") is not None:
            item["temperatura_actual"] = attrs.get("current_temperature")
        if attrs.get("temperature") is not None:
            item["temperatura_objetivo"] = attrs.get("temperature")
        if attrs.get("hvac_modes"):
            item["modos_hvac"] = attrs.get("hvac_modes")

    return item


async def listar_dispositivos(silencioso: bool = False) -> list[dict]:
    """Obtiene los dispositivos (light, switch, climate) actuales desde Home Assistant."""
    if not esta_configurado():
        if silencioso:
            return []
        raise HomeAssistantError(
            "Todavía no estoy conectado a Home Assistant. Falta configurar HA_TOKEN en el archivo .env."
        )

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{_ha_url()}/api/states", headers=_headers())
    except httpx.RequestError as e:
        if silencioso:
            return []
        raise HomeAssistantError(
            "No puedo conectar con Home Assistant ahora mismo. Comprueba que el contenedor esté encendido."
        ) from e

    if resp.status_code == 401:
        if silencioso:
            return []
        raise HomeAssistantError(
            "Home Assistant rechazó el token de acceso. Revisa el valor de HA_TOKEN."
        )
    if resp.status_code >= 400:
        if silencioso:
            return []
        raise HomeAssistantError(f"Home Assistant devolvió un error ({resp.status_code}).")

    datos = resp.json()
    dispositivos = []
    for raw in datos:
        formateado = _formatear_entidad(raw)
        if formateado:
            dispositivos.append(formateado)
    dispositivos.sort(key=lambda d: (d["dominio"], not d.get("es_grupo", False), normalizar_texto(d["nombre"])))
    return dispositivos


def buscar_dispositivos(
    dispositivos: list[dict],
    objetivo: str | None,
    dominio: str | None = None,
) -> list[dict]:
    """
    Busca uno o varios dispositivos que coincidan por entity_id, nombre natural,
    sinónimos de habitación o grupo de Home Assistant.
    """
    candidatos = [d for d in dispositivos if dominio is None or d["dominio"] == dominio]
    if not candidatos:
        return []
    if not objetivo or not isinstance(objetivo, str):
        return candidatos if len(candidatos) == 1 else []

    obj_norm = normalizar_texto(objetivo)
    if not obj_norm:
        return []

    # 1. Coincidencia exacta por entity_id o nombre normalizado
    for d in candidatos:
        if d["entity_id"].lower() == obj_norm or normalizar_texto(d["nombre"]) == obj_norm:
            return [d]

    # 2. Coincidencia por tokens significativos + sinónimos (comparando nombre Y entity_id)
    tokens_obj = _tokens_significativos(objetivo)
    if not tokens_obj:
        return []

    coincidencias: list[tuple[int, dict]] = []
    for d in candidatos:
        object_id = d["entity_id"].split(".", 1)[-1].replace("_", " ")
        tokens_dev = _tokens_significativos(f"{d['nombre']} {object_id}")
        score = len(tokens_obj & tokens_dev)
        if score > 0:
            coincidencias.append((score, d))

    if not coincidencias:
        return []

    max_score = max(score for score, _ in coincidencias)
    mejores = [d for score, d in coincidencias if score == max_score]

    # Si entre los mejores hay un grupo de HA (ej. light.luces_del_salon), priorizamos el grupo
    grupos = [d for d in mejores if d.get("es_grupo")]
    if grupos:
        return [grupos[0]]

    return mejores


def buscar_dispositivo(
    dispositivos: list[dict],
    objetivo: str | None,
    dominio: str | None = None,
) -> dict | None:
    """Devuelve el mejor dispositivo único coincidente (wrapper sobre buscar_dispositivos)."""
    encontrados = buscar_dispositivos(dispositivos, objetivo, dominio=dominio)
    return encontrados[0] if encontrados else None


async def llamar_servicio(dominio: str, servicio: str, payload: dict) -> list[dict]:
    """Ejecuta un servicio en Home Assistant (POST /api/services/{dominio}/{servicio})."""
    print(f"[DOMÓTICA] POST /api/services/{dominio}/{servicio} -> {payload}")
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                f"{_ha_url()}/api/services/{dominio}/{servicio}",
                headers=_headers(),
                json=payload,
            )
    except httpx.RequestError as e:
        raise HomeAssistantError(
            "No puedo conectar con Home Assistant ahora mismo."
        ) from e

    if resp.status_code == 401:
        raise HomeAssistantError("Home Assistant rechazó el token HA_TOKEN.")
    if resp.status_code >= 400:
        raise HomeAssistantError(
            f"Home Assistant devolvió error {resp.status_code} al ejecutar {dominio}.{servicio}."
        )
    try:
        return resp.json()
    except ValueError:
        return []


async def controlar_luz(
    entity_id: str | list[str],
    accion: str,
    brillo_pct: int | None = None,
    color: str | None = None,
) -> dict:
    accion_norm = normalizar_texto(accion)
    if accion_norm in {"apagar", "off"}:
        await llamar_servicio("light", "turn_off", {"entity_id": entity_id})
        return {"entity_id": entity_id, "accion": "apagar"}

    if accion_norm in {"alternar", "toggle"} and brillo_pct is None and color is None:
        await llamar_servicio("light", "toggle", {"entity_id": entity_id})
        return {"entity_id": entity_id, "accion": "alternar"}

    payload: dict = {"entity_id": entity_id}
    if brillo_pct is not None:
        payload["brightness_pct"] = max(1, min(100, int(brillo_pct)))
    rgb = resolver_color_rgb(color)
    if rgb is not None:
        payload["rgb_color"] = rgb

    try:
        await llamar_servicio("light", "turn_on", payload)
    except HomeAssistantError:
        # Si la bombilla no soporta rgb_color o brightness_pct (ej. bombilla solo blanca/on-off), reintentamos sin ellos
        if "rgb_color" in payload or "brightness_pct" in payload:
            fallback = {"entity_id": entity_id}
            if "brightness_pct" in payload and "rgb_color" in payload:
                fallback["brightness_pct"] = payload["brightness_pct"]
                try:
                    await llamar_servicio("light", "turn_on", fallback)
                    return {
                        "entity_id": entity_id,
                        "accion": "encender",
                        "brillo_pct": fallback.get("brightness_pct"),
                        "color_rgb": None,
                    }
                except HomeAssistantError:
                    pass
            await llamar_servicio("light", "turn_on", {"entity_id": entity_id})
            return {"entity_id": entity_id, "accion": "encender", "brillo_pct": None, "color_rgb": None}
        raise

    return {
        "entity_id": entity_id,
        "accion": "encender",
        "brillo_pct": payload.get("brightness_pct"),
        "color_rgb": payload.get("rgb_color"),
    }


async def controlar_interruptor(entity_id: str | list[str], accion: str) -> dict:
    accion_norm = normalizar_texto(accion)
    if accion_norm in {"apagar", "off"}:
        servicio = "turn_off"
    elif accion_norm in {"alternar", "toggle"}:
        servicio = "toggle"
    else:
        servicio = "turn_on"

    await llamar_servicio("switch", servicio, {"entity_id": entity_id})
    return {"entity_id": entity_id, "accion": accion_norm}


async def controlar_clima(
    entity_id: str,
    temperatura: float | None = None,
    modo: str | None = None,
) -> dict:
    modo_ha = resolver_modo_clima(modo)
    if modo_ha is not None:
        await llamar_servicio(
            "climate",
            "set_hvac_mode",
            {"entity_id": entity_id, "hvac_mode": modo_ha},
        )
    if temperatura is not None and modo_ha != "off":
        temp_clamped = max(10.0, min(32.0, float(temperatura)))
        await llamar_servicio(
            "climate",
            "set_temperature",
            {"entity_id": entity_id, "temperature": temp_clamped},
        )
    else:
        temp_clamped = None

    return {
        "entity_id": entity_id,
        "modo": modo_ha,
        "temperatura": temp_clamped,
    }


async def controlar_todos(accion: str, dominio: str = "all") -> dict:
    accion_norm = normalizar_texto(accion)
    servicio = "turn_off" if accion_norm in {"apagar", "off"} else "turn_on"
    dom_norm = normalizar_texto(dominio)

    if dom_norm in {"light", "luces", "luz"}:
        dominios = ["light"]
    elif dom_norm in {"switch", "enchufes", "interruptores"}:
        dominios = ["switch"]
    else:
        dominios = ["light", "switch"]

    dispositivos = await listar_dispositivos()
    afectados = []
    for dom in dominios:
        # Evitamos duplicar entidades de grupo si ya mandamos las individuales
        ids = [d["entity_id"] for d in dispositivos if d["dominio"] == dom and not d.get("es_grupo")]
        if not ids:
            ids = [d["entity_id"] for d in dispositivos if d["dominio"] == dom]
        if ids:
            await llamar_servicio(dom, servicio, {"entity_id": ids})
            afectados.extend(ids)

    return {"accion": servicio, "dominios": dominios, "afectados": afectados}


def resumir_dispositivos_para_prompt(dispositivos: list[dict]) -> str:
    """Resumen compacto de los dispositivos y su estado actual para el system prompt de DeepSeek."""
    if not dispositivos:
        return "ninguno disponible (Home Assistant no configurado o sin conexión)"

    partes = []
    for d in dispositivos:
        extra = []
        if d.get("es_grupo"):
            extra.append("grupo")
        if d["dominio"] == "light" and d["estado"] == "on" and "brillo_pct" in d:
            extra.append(f"brillo {d['brillo_pct']}%")
        elif d["dominio"] == "climate":
            if "temperatura_actual" in d:
                extra.append(f"actual {d['temperatura_actual']}°C")
            if "temperatura_objetivo" in d:
                extra.append(f"objetivo {d['temperatura_objetivo']}°C")
        detalle = f", {', '.join(extra)}" if extra else ""
        partes.append(f"{d['nombre']} [{d['entity_id']}]: {d['estado']}{detalle}")
    return "; ".join(partes)
