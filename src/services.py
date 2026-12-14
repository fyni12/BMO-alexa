from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import re
from src.deepseekClient import consultar_deepseek, registrar_interaccion
from src.models import Alarma

_HORA_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def normalizar_hora(hora: str | None) -> str | None:
    """Valida y normaliza una hora en formato 24h HH:MM (00:00 a 23:59)."""
    if not isinstance(hora, str):
        return None
    match = _HORA_RE.match(hora.strip())
    if not match:
        return None
    horas, minutos = int(match.group(1)), int(match.group(2))
    if not (0 <= horas <= 23 and 0 <= minutos <= 59):
        return None
    return f"{horas:02d}:{minutos:02d}"


def formatear_hora_hablada(hora: str) -> str:
    """Convierte 'HH:MM' a una expresión natural en español de España para TTS."""
    norm = normalizar_hora(hora)
    if not norm:
        return hora
    h24, m = map(int, norm.split(":"))

    if h24 == 0:
        h12, franja = 12, "de la noche"
    elif 1 <= h24 <= 5:
        h12, franja = h24, "de la madrugada"
    elif 6 <= h24 <= 11:
        h12, franja = h24, "de la mañana"
    elif h24 == 12:
        h12, franja = 12, "del mediodía"
    elif 13 <= h24 <= 20:
        h12, franja = h24 - 12, "de la tarde"
    else:
        h12, franja = h24 - 12, "de la noche"

    articulo = "la una" if h12 == 1 else f"las {h12}"

    if m == 0:
        return f"{articulo} {franja}"
    if m == 15:
        return f"{articulo} y cuarto {franja}"
    if m == 30:
        return f"{articulo} y media {franja}"
    return f"{articulo} y {m} {franja}"


def _etiqueta_es_generica(etiqueta: str | None) -> bool:
    return not etiqueta or etiqueta.strip().lower() in {"alarma", "aviso", "temporizador"}


def _describir_alarma(hora: str, etiqueta: str) -> str:
    hora_txt = formatear_hora_hablada(hora)
    if _etiqueta_es_generica(etiqueta):
        return f"a {hora_txt}"
    return f"a {hora_txt} para {etiqueta}"


async def _buscar_alarma(hora: str | None, etiqueta: str | None) -> Alarma | None:
    horas_busqueda = [hora] if hora else []
    if hora and hora.startswith("0") and not hora.startswith("00:"):
        horas_busqueda.append(hora.lstrip("0"))

    alarma = None
    if hora and etiqueta:
        patron = re.compile(re.escape(etiqueta), re.IGNORECASE)
        alarma = await Alarma.find_one(
            Alarma.activa == True,
            {"hora": {"$in": horas_busqueda}},
            {"etiqueta": patron},
        )
    if not alarma and hora:
        alarma = await Alarma.find_one(
            Alarma.activa == True,
            {"hora": {"$in": horas_busqueda}},
        )
    if not alarma and etiqueta:
        patron = re.compile(re.escape(etiqueta), re.IGNORECASE)
        alarma = await Alarma.find_one(
            Alarma.activa == True,
            {"etiqueta": patron},
        )
    return alarma


async def _ejecutar_accion(accion: str, datos: dict) -> dict:
    match accion:
        case "crear_alarma":
            en_minutos_raw = datos.get("en_minutos")
            hora_raw = datos.get("hora")
            en_minutos: int | None = None

            if en_minutos_raw is not None:
                try:
                    en_minutos = int(en_minutos_raw)
                except (TypeError, ValueError):
                    en_minutos = None

            if en_minutos is not None and en_minutos > 0:
                objetivo = datetime.now(ZoneInfo("Europe/Madrid")) + timedelta(minutes=en_minutos)
                hora = objetivo.strftime("%H:%M")
            else:
                hora = normalizar_hora(hora_raw)

            if not hora:
                return {
                    "accion": "error",
                    "mensaje": "No entendí bien la hora de la alarma. Dime a qué hora o en cuántos minutos quieres ponerla.",
                }

            etiqueta_raw = datos.get("etiqueta")
            etiqueta = (etiqueta_raw.strip() if isinstance(etiqueta_raw, str) else "") or "Alarma"

            nueva_alarma = Alarma(hora=hora, etiqueta=etiqueta)
            await nueva_alarma.insert()

            hora_hablada = formatear_hora_hablada(hora)
            if en_minutos is not None and en_minutos > 0:
                unidad = "minuto" if en_minutos == 1 else "minutos"
                if _etiqueta_es_generica(etiqueta):
                    msg = f"Listo, te avisaré en {en_minutos} {unidad}, a {hora_hablada}."
                else:
                    msg = f"Listo, he puesto el aviso de {etiqueta} en {en_minutos} {unidad}, a {hora_hablada}."
            else:
                if _etiqueta_es_generica(etiqueta):
                    msg = f"Hecho, he puesto una alarma a {hora_hablada}."
                else:
                    msg = f"Hecho, alarma de {etiqueta} programada a {hora_hablada}."

            return {
                "accion": "crear_alarma",
                "mensaje": msg,
                "datos": {"hora": hora, "etiqueta": etiqueta},
            }

        case "listar_alarmas":
            alarmas = await Alarma.find(Alarma.activa == True).sort("+hora").to_list()

            if not alarmas:
                return {
                    "accion": "listar_alarmas",
                    "mensaje": "No tienes ninguna alarma activa ahora mismo.",
                    "datos": [],
                }

            lista = [{"hora": a.hora, "etiqueta": a.etiqueta} for a in alarmas]
            partes = [_describir_alarma(a.hora, a.etiqueta) for a in alarmas]

            if len(partes) == 1:
                msg = f"Tienes una alarma activa, {partes[0]}."
            else:
                resumen = ", ".join(partes[:-1]) + f" y {partes[-1]}"
                msg = f"Tienes {len(partes)} alarmas activas: {resumen}."

            return {
                "accion": "listar_alarmas",
                "mensaje": msg,
                "datos": lista,
            }

        case "modificar_alarma":
            hora_actual_raw = datos.get("hora_actual")
            etiqueta_actual_raw = datos.get("etiqueta_actual")
            nueva_hora_raw = datos.get("nueva_hora")
            nueva_etiqueta_raw = datos.get("nueva_etiqueta")

            hora_actual = normalizar_hora(hora_actual_raw) if hora_actual_raw else None
            etiqueta_actual = (
                etiqueta_actual_raw.strip()
                if isinstance(etiqueta_actual_raw, str) and etiqueta_actual_raw.strip()
                else None
            )
            nueva_hora = normalizar_hora(nueva_hora_raw) if nueva_hora_raw else None
            nueva_etiqueta = (
                nueva_etiqueta_raw.strip()
                if isinstance(nueva_etiqueta_raw, str) and nueva_etiqueta_raw.strip()
                else None
            )

            if nueva_hora_raw and not nueva_hora:
                return {
                    "accion": "error",
                    "mensaje": "No entendí bien la nueva hora para esa alarma.",
                }
            if not nueva_hora and not nueva_etiqueta:
                return {
                    "accion": "error",
                    "mensaje": "Dime a qué hora o a qué nombre quieres cambiar la alarma.",
                }

            alarma = await _buscar_alarma(hora_actual, etiqueta_actual)
            if not alarma and not hora_actual and not etiqueta_actual:
                activas = await Alarma.find(Alarma.activa == True).to_list()
                if len(activas) == 1:
                    alarma = activas[0]

            if not alarma:
                return {
                    "accion": "modificar_alarma",
                    "mensaje": "No encontré esa alarma activa para modificarla.",
                    "datos": {},
                }

            if nueva_hora:
                alarma.hora = nueva_hora
            if nueva_etiqueta:
                alarma.etiqueta = nueva_etiqueta
            await alarma.save()

            desc = _describir_alarma(alarma.hora, alarma.etiqueta)
            return {
                "accion": "modificar_alarma",
                "mensaje": f"Perfecto, he actualizado tu alarma {desc}.",
                "datos": {"hora": alarma.hora, "etiqueta": alarma.etiqueta},
            }

        case "borrar_alarma":
            todas = bool(datos.get("todas", False))
            hora_raw = datos.get("hora")
            etiqueta_raw = datos.get("etiqueta")
            etiqueta = etiqueta_raw.strip() if isinstance(etiqueta_raw, str) and etiqueta_raw.strip() else None

            if todas:
                resultado_borrado = await Alarma.find(Alarma.activa == True).delete()
                total = resultado_borrado.deleted_count if resultado_borrado else 0

                if total == 0:
                    return {
                        "accion": "borrar_alarma",
                        "mensaje": "No tenías ninguna alarma activa que borrar.",
                        "datos": {"todas": True, "eliminadas": 0},
                    }

                if total == 1:
                    msg = "Listo, he borrado tu única alarma activa."
                else:
                    msg = f"Listo, he borrado tus {total} alarmas activas."

                return {
                    "accion": "borrar_alarma",
                    "mensaje": msg,
                    "datos": {"todas": True, "eliminadas": total},
                }

            hora = normalizar_hora(hora_raw) if hora_raw else None
            if hora_raw and not hora:
                return {
                    "accion": "error",
                    "mensaje": "No entendí bien la hora de la alarma que quieres borrar.",
                }

            if not hora and not etiqueta:
                activas = await Alarma.find(Alarma.activa == True).to_list()
                if len(activas) == 1:
                    alarma = activas[0]
                else:
                    return {
                        "accion": "borrar_alarma",
                        "mensaje": "Dime cuál de tus alarmas quieres borrar, o si prefieres borrarlas todas.",
                        "datos": {"hora": None, "etiqueta": None},
                    }
            else:
                alarma = await _buscar_alarma(hora, etiqueta)

            if not alarma:
                if hora and etiqueta:
                    criterio = f"a {formatear_hora_hablada(hora)} de {etiqueta}"
                elif hora:
                    criterio = f"a {formatear_hora_hablada(hora)}"
                else:
                    criterio = f"de {etiqueta}"
                return {
                    "accion": "borrar_alarma",
                    "mensaje": f"No encontré ninguna alarma activa {criterio}.",
                    "datos": {"hora": hora, "etiqueta": etiqueta},
                }

            hora_borrada = alarma.hora
            etiqueta_borrada = alarma.etiqueta
            await alarma.delete()

            if _etiqueta_es_generica(etiqueta_borrada):
                msg = f"Hecho, he borrado la alarma de {formatear_hora_hablada(hora_borrada)}."
            else:
                msg = f"Hecho, he borrado la alarma de {etiqueta_borrada} de {formatear_hora_hablada(hora_borrada)}."

            return {
                "accion": "borrar_alarma",
                "mensaje": msg,
                "datos": {"hora": hora_borrada, "etiqueta": etiqueta_borrada},
            }

        case _:
            return {
                "accion": "error",
                "mensaje": f"Todavía no sé hacer esa acción: {accion}.",
            }


async def procesar_alarma(texto_usuario: str) -> dict:
    alarmas_activas_docs = await Alarma.find(Alarma.activa == True).sort("+hora").to_list()
    alarmas_activas = [
        {"hora": a.hora, "etiqueta": a.etiqueta} for a in alarmas_activas_docs
    ]

    resultado = await consultar_deepseek(texto_usuario, alarmas_activas=alarmas_activas)

    if resultado["tipo"] != "acciones":
        respuesta = resultado["respuesta"]
        registrar_interaccion(texto_usuario, respuesta)
        return {
            "accion": "chat",
            "mensaje": respuesta,
        }

    acciones = resultado["acciones"]
    resultados = [
        await _ejecutar_accion(item["accion"], item["datos"])
        for item in acciones
    ]

    if len(resultados) == 1:
        respuesta_final = resultados[0]
    else:
        mensaje_combinado = " ".join(r["mensaje"] for r in resultados if r.get("mensaje"))
        respuesta_final = {
            "accion": "multiple",
            "mensaje": mensaje_combinado,
            "datos": resultados,
        }

    registrar_interaccion(texto_usuario, respuesta_final.get("mensaje", ""))
    return respuesta_final
