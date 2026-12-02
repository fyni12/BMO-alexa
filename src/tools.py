ALARMAS_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "crear_alarma",
            "description": "Programa una nueva alarma a una hora específica.",
            "parameters": {
                "type": "object",
                "properties": {
                    "hora": {
                        "type": "string",
                        "description": (
                            "Hora en formato 24h HH:MM según uso en España: "
                            "'12 y X de la mañana' o 'del mediodía' es '12:XX' (NUNCA '00:XX'); "
                            "'12 y X de la noche' o 'de la madrugada' es '00:XX'; "
                            "de 1 a 11 'de la tarde/noche' suma 12h ('13:XX' a '23:XX')."
                        ),
                    },
                    "etiqueta": {
                        "type": "string",
                        "description": (
                            "Motivo o nombre corto de la alarma (ej. Clase de empotradas). "
                            "Si no se indica motivo, usa 'Alarma'."
                        ),
                    },
                },
                "required": ["hora"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_alarmas",
            "description": (
                "Consulta todas las alarmas que están programadas actualmente."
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