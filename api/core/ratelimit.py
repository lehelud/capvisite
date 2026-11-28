"""Limitation de débit d'une application publique, partagée entre instances via app.journal.

Les fonctions Vercel ne gardent pas d'état : on compte en base les événements récents.
- Quota GLOBAL du fournisseur LLM (Groq est limité au niveau de l'organisation : tokens et requêtes, par minute
  et par jour) : c'est le goulot de l'appli.
- Limites PAR VISITEUR : messages par session et par empreinte d'IP.
Toutes les valeurs viennent de api/core/config.py (variables d'environnement).
"""

from __future__ import annotations

import json

from api.core import config, db

_SQL_COMPTE = """
SELECT count(*) AS n
FROM app.journal
WHERE evenement = %s AND {cond} AND horodatage > now() - make_interval(secs => %s)"""

_SQL_LLM = """
SELECT coalesce(sum((detail->>'tokens')::int), 0) AS tokens, coalesce(sum((detail->>'appels')::int), 0) AS appels
FROM app.journal
WHERE evenement = 'llm' AND horodatage > now() - make_interval(secs => %s)"""


def journaliser(evenement: str, id_ca: str | None, session: str | None, detail: dict | None = None) -> None:
    """Journal SANS contenu personnel : jamais le texte du message, seulement compteurs et identifiants techniques."""
    try:
        db.ecrire(
            "INSERT INTO app.journal (id_ca, session, evenement, detail) VALUES (%s, %s, %s, %s)",
            (id_ca, session, evenement, json.dumps(detail or {}, ensure_ascii=False)),
        )
    except Exception:  # noqa: BLE001 — le journal ne doit jamais faire échouer une réponse
        pass


def compter(evenement: str, *, secondes: float, session: str | None = None, ip: str | None = None) -> int:
    cond, val = ("session = %s", session) if session is not None else ("detail->>'ip' = %s", ip)
    lignes = db.lire_app(_SQL_COMPTE.format(cond=cond), (evenement, val, secondes))
    return int(lignes[0]["n"]) if lignes else 0


def consommation_llm(secondes: float) -> tuple[int, int]:
    lignes = db.lire_app(_SQL_LLM, (secondes,))
    return (int(lignes[0]["tokens"]), int(lignes[0]["appels"])) if lignes else (0, 0)


def verifier_visiteur(session: str, ip: str) -> str | None:
    """Message si le visiteur a atteint sa limite, sinon None."""
    try:
        if compter("chat", secondes=3600, session=session) >= config.LIMITE_MESSAGES_SESSION_HEURE:
            return "Limite de messages atteinte pour cette session (démo publique). Réessayez dans une heure."
        if compter("chat", secondes=86400, ip=ip) >= config.LIMITE_MESSAGES_IP_JOUR:
            return "Limite quotidienne de la démonstration atteinte pour votre connexion."
    except Exception:  # noqa: BLE001 — base indisponible : l'appel échouera plus loin, proprement
        return None
    return None


def verifier_quota_llm(budget_demande: int) -> str | None:
    """Refuse d'emblée une demande qui ne tiendrait pas dans le quota restant de l'organisation.

    On réserve la consommation ESTIMÉE d'une demande (LLM_TOKENS_ESTIMES_DEMANDE), pas son budget maximal :
    réserver 6 000 tokens sur 8 000/min ne laissait passer qu'une demande par minute pour tout le site.
    Si l'estimation est dépassée, Groq répond 429 et llm_garde prend le relais (une attente, puis message)."""
    reserve = min(budget_demande, config.LLM_TOKENS_ESTIMES_DEMANDE)
    try:
        tok_min, req_min = consommation_llm(60)
        tok_jour, req_jour = consommation_llm(86400)
    except Exception:  # noqa: BLE001
        return None
    if tok_jour + reserve > config.LLM_QUOTA_TOKENS_JOUR or req_jour >= config.LLM_QUOTA_REQUETES_JOUR:
        return "Quota quotidien du LLM de la démonstration atteint : les boutons de la carte restent utilisables."
    if tok_min + reserve > config.LLM_QUOTA_TOKENS_MIN or req_min >= config.LLM_QUOTA_REQUETES_MIN:
        return config.MESSAGE_DEMO_SOLLICITEE
    return None
