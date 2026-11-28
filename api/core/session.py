"""Session = persona choisi (« Je suis… ») dans un cookie signé HMAC. Pas d'authentification réelle (démo).

Le LLM ne voit jamais ce cookie : `id_ca` est lu ici puis injecté dans les outils.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time

from api.core import config

NOM_COOKIE = "capvisite_session"
DUREE_S = 12 * 3600
_FORMAT_ID_CA = re.compile(r"^CA\d{2}$")


def _cle() -> bytes:
    if not config.SESSION_SECRET:
        raise RuntimeError("SESSION_SECRET non configurée")
    return config.SESSION_SECRET.encode()


def _signature(charge: str) -> str:
    return hmac.new(_cle(), charge.encode(), hashlib.sha256).hexdigest()[:32]


def creer(id_ca: str) -> str:
    if not _FORMAT_ID_CA.match(id_ca):
        raise ValueError("identifiant de chargé d'affaires invalide")
    charge = f"{id_ca}.{secrets.token_hex(8)}.{int(time.time())}"
    return f"{charge}.{_signature(charge)}"


def lire(jeton: str | None) -> dict | None:
    """Renvoie {"id_ca", "session"} si le jeton est valide et non expiré, sinon None."""
    if not jeton or jeton.count(".") != 3:
        return None
    id_ca, sid, horodatage, sig = jeton.split(".")
    charge = f"{id_ca}.{sid}.{horodatage}"
    if not hmac.compare_digest(sig, _signature(charge)):
        return None
    if not _FORMAT_ID_CA.match(id_ca) or not horodatage.isdigit() or time.time() - int(horodatage) > DUREE_S:
        return None
    return {"id_ca": id_ca, "session": sid}


def empreinte_ip(ip: str | None) -> str:
    """Pseudonymise l'adresse IP (jamais stockée en clair) pour la limitation de débit."""
    return hmac.new(_cle(), (ip or "inconnue").encode(), hashlib.sha256).hexdigest()[:16]
