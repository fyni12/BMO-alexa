ALARMAS_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "crear_alarma",
            "description": (
                "Programa una nueva alarma a una hora específica o dentro de un número de minutos "
                "(por ejemplo para temporizadores o avisos relativos)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "hora": {
                        "type": "string",
                        "description": (
                            "Hora exacta en formato 24h HH:MM según uso en España: "
                            "'12 y X de la mañana' o 'del mediodía' es '12:XX' (NUNCA '00:XX'); "
                            "'12 y X de la noche' o 'de la madrugada' es '00:XX'; "
                            "de 1 a 11 'de la tarde/noche' suma 12h ('13:XX' a '23:XX'). "
                            "Omitir si se usa 'en_minutos'."
                        ),
                    },
                    "en_minutos": {
                        "type": "integer",
                        "description": (
                            "Número de minutos desde ahora para programar la alarma o temporizador "
                            "(ej. 5 para 'en cinco minutos', 30 para 'en media hora', 90 para 'en una hora y media'). "
                            "Úsalo siempre que el usuario pida un tiempo relativo."
                        ),
                    },
                    "etiqueta": {
                        "type": "string",
                        "description": (
                            "Motivo o nombre corto de la alarma (ej. Clase de empotradas, Pasta, Medicina). "
                            "Si no se indica motivo, usa 'Alarma'."
                        ),
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_alarmas",
            "description": (
                "Consulta todas las alarmas que están programadas y activas actualmente."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "modificar_alarma",
            "description": (
                "Cambia la hora y/o la etiqueta de una alarma activa existente."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "hora_actual": {
                        "type": "string",
                        "description": "Hora actual de la alarma a modificar en formato 24h HH:MM.",
                    },
                    "etiqueta_actual": {
                        "type": "string",
                        "description": "Etiqueta actual de la alarma a modificar, si se conoce.",
                    },
                    "nueva_hora": {
                        "type": "string",
                        "description": "Nueva hora en formato 24h HH:MM.",
                    },
                    "nueva_etiqueta": {
                        "type": "string",
                        "description": "Nueva etiqueta o motivo para la alarma.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "borrar_alarma",
            "description": (
                "Elimina o desactiva una alarma existente por su hora, por su etiqueta/nombre, "
                "o borra todas las alarmas a la vez si el usuario lo pide."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "hora": {
                        "type": "string",
                        "description": "Hora de la alarma a borrar en formato 24h HH:MM.",
                    },
                    "etiqueta": {
                        "type": "string",
                        "description": "Nombre o etiqueta de la alarma a borrar si no se indicó la hora.",
                    },
                    "todas": {
                        "type": "boolean",
                        "description": "Ponlo en true solo si el usuario pide explícitamente borrar todas las alarmas.",
                    },
                },
                "required": [],
            },
        },
    },
]
