"""Visit preparation. An optional local model can only reorder existing checks."""
from __future__ import annotations

import http.client
import json
import os
import threading

_MODEL_SLOT = threading.BoundedSemaphore(1)
BASIC_CHECKS = (
    "Confirmer la disponibilité et la date de remise des clés.",
    "Tester le bruit fenêtres ouvertes et fermées pendant la visite.",
    "Vérifier l’état des équipements et demander lesquels figurent au bail.",
)


def local_model() -> str:
    model = os.getenv("RADAR_OLLAMA_MODEL", "").strip()
    return model if model and "cloud" not in model.casefold() else ""


def checklist(listing: dict) -> list[str]:
    match = listing.get("match") or {}
    missing = match.get("missing") or []
    conflicts = match.get("conflicts") or []
    return list(dict.fromkeys([*missing, *conflicts, *BASIC_CHECKS]))


def order_locally(checks: list[str], model: str) -> list[str]:
    """The model receives only checklist topics. It cannot change a criterion or score."""
    if not model or not _MODEL_SLOT.acquire(blocking=False):
        raise ValueError("Le modèle local est indisponible.")
    connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=30)
    try:
        # Send only broad categories; exclude the address, URL, notes and profile values.
        topics = ("budget", "garage", "stationnement", "commune", "étage", "DPE",
                  "ascenseur", "bail", "chambre", "bruit", "équipement", "disponibilité",
                  "trajet", "surface", "état")
        items = [[i, [word for word in topics if word.casefold() in check.casefold()]]
                 for i, check in enumerate(checks)]
        schema = {"type": "object", "required": ["order"], "properties": {
            "order": {"type": "array", "items": {"type": "integer"}}}}
        request = {"model": model, "stream": False, "format": schema,
                   "messages": [{"role": "system", "content":
                                 "Pour une visite locative, place d’abord les vérifications qui peuvent "
                                 "écarter le logement. Renvoie dans order chaque identifiant une seule fois."},
                                {"role": "user", "content": json.dumps(items, ensure_ascii=False)}]}
        connection.request("POST", "/api/chat", json.dumps(request).encode(), {"Content-Type": "application/json"})
        response = connection.getresponse()
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            raise ValueError("Réponse du modèle indisponible.")
        result = json.loads(json.loads(raw)["message"]["content"])["order"]
        if (not isinstance(result, list) or not all(type(index) is int for index in result)
                or sorted(result) != list(range(len(checks)))):
            raise ValueError("Classement du modèle incomplet.")
        return [checks[index] for index in result]
    finally:
        connection.close()
        _MODEL_SLOT.release()


def prepare(listing: dict, use_model: bool = False) -> dict:
    checks = checklist(listing)
    model = local_model()
    result = {"checks": checks, "orderedBy": "criteria", "modelEnabled": bool(model)}
    if use_model:
        try:
            result["checks"] = order_locally(checks, model)
            result["orderedBy"] = "model"
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            result["notice"] = "Classement local indisponible. Les points à vérifier sont affichés dans l’ordre du profil."
    return result
