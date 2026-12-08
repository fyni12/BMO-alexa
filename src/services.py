import re
from src.deepseekClient import consultar_deepseek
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


async def _ejecutar_accion(accion: str, datos: dict) -> dict:
    match accion:
        case "crear_alarma":
            hora = normalizar_hora(datos.get("hora"))
            if not hora:
                return {
                    "accion": "error",
                    "mensaje": "No entendí bien la hora de la alarma. Dime una hora válida.",
                }

            etiqueta_raw = datos.get("etiqueta")
            etiqueta = (etiqueta_raw.strip() if isinstance(etiqueta_raw, str) else "") or "Alarma"

            nueva_alarma = Alarma(hora=hora, etiqueta=etiqueta)
            await nueva_alarma.insert()

            return {
                "accion": "crear_alarma",
                "mensaje": f"Alarma programada a las {hora} ({etiqueta}).",
                "datos": {"hora": hora, "etiqueta": etiqueta},
            }

        case "listar_alarmas":
            alarmas = await Alarma.find(Alarma.activa == True).to_list()

            if not alarmas:
                return {
                    "accion": "listar_alarmas",
                    "mensaje": "No tienes ninguna alarma activa ahora mismo.",
                    "datos": [],
                }

            lista = [
                {"hora": a.hora, "etiqueta": a.etiqueta} for a in alarmas
            ]
            resumen = ", ".join(
                [f"{a.hora} ({a.etiqueta})" for a in alarmas]
            )
            return {
                "accion": "listar_alarmas",
                "mensaje": f"Tienes estas alarmas activas: {resumen}.",
                "datos": lista,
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

                return {
                    "accion": "borrar_alarma",
                    "mensaje": f"Listo, he borrado todas tus alarmas activas ({total} en total).",
                    "datos": {"todas": True, "eliminadas": total},
                }

            hora = normalizar_hora(hora_raw) if hora_raw else None
            if hora_raw and not hora:
                return {
                    "accion": "error",
                    "mensaje": "No entendí bien la hora de la alarma que quieres borrar.",
                }

            if not hora and not etiqueta:
                return {
                    "accion": "borrar_alarma",
                    "mensaje": "No me indicaste qué alarma quieres borrar.",
                    "datos": {"hora": None, "etiqueta": None},
                }

            alarma = None
            horas_busqueda = [hora] if hora else []
            if hora and hora.startswith("0") and not hora.startswith("00:"):
                horas_busqueda.append(hora.lstrip("0"))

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

            if not alarma:
                if hora and etiqueta:
                    criterio = f"a las {hora} ({etiqueta})"
                elif hora:
                    criterio = f"a las {hora}"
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

            return {
                "accion": "borrar_alarma",
                "mensaje": f"Alarma de las {hora_borrada} ({etiqueta_borrada}) eliminada.",
                "datos": {"hora": hora_borrada, "etiqueta": etiqueta_borrada},
            }

        case _:
            return {
                "accion": "error",
                "mensaje": f"Acción no soportada todavía: {accion}",
            }


async def procesar_alarma(texto_usuario: str) -> dict:
    resultado = await consultar_deepseek(texto_usuario)

    if resultado["tipo"] != "acciones":
        return {
            "accion": "chat",
            "mensaje": resultado["respuesta"],
        }

    acciones = resultado["acciones"]
    resultados = [
        await _ejecutar_accion(item["accion"], item["datos"])
        for item in acciones
    ]

    if len(resultados) == 1:
        return resultados[0]

    mensaje_combinado = " ".join(r["mensaje"] for r in resultados if r.get("mensaje"))
    return {
        "accion": "multiple",
        "mensaje": mensaje_combinado,
        "datos": resultados,
    }