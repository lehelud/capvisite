"""Enveloppe autour de `llm.chat` (llm.py reste une copie conforme, on n'y touche pas).

Rôle :
1. refuser un appel qui ferait dépasser le budget de tokens de la demande ;
2. sur un 429 du fournisseur (Groq), attendre UNE fois `retry-after` (plafonné, et seulement si le délai de la
   demande le permet), puis abandonner avec `DemoSollicitee` -> l'interface affiche « démo très sollicitée ».

Remarque : le client OpenAI créé par llm.py refait déjà lui-même jusqu'à 2 tentatives sur un 429. On ne peut pas
le désactiver sans modifier llm.py ; on en tient compte en mesurant le temps réellement écoulé.
"""

from __future__ import annotations

import time

from api.core import config, llm


class DemoSollicitee(RuntimeError):
    """Quota du fournisseur atteint (429 persistant ou quota global de l'appli épuisé)."""


class BudgetDepasse(RuntimeError):
    """Le budget de tokens de cette demande est consommé."""


def est_limite_debit(e: Exception) -> bool:
    s = str(e).lower()
    return getattr(e, "status_code", None) == 429 or "rate limit" in s or "rate_limit" in s or "error code: 429" in s


def retry_after(e: Exception) -> float | None:
    try:
        return float(e.response.headers.get("retry-after"))  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return None


def tokens_consommes() -> int:
    return llm.usage().total


def chat(
    messages: list[dict], tools: list[dict] | None, *, budget_tokens: int, echeance: float, attendre=time.sleep
) -> llm.LLMResponse:
    """`echeance` = horodatage (time.time()) au-delà duquel la demande doit avoir répondu."""
    if tokens_consommes() >= budget_tokens:
        raise BudgetDepasse(f"{tokens_consommes()} tokens consommés sur {budget_tokens}")
    try:
        return llm.chat(messages, tools)
    except Exception as e:  # noqa: BLE001
        if not est_limite_debit(e):
            raise
        attente = min(retry_after(e) or config.LLM_ATTENTE_429_DEFAUT_S, config.LLM_ATTENTE_429_MAX_S)
        if time.time() + attente > echeance:
            raise DemoSollicitee(config.MESSAGE_DEMO_SOLLICITEE) from e
        attendre(attente)
    try:
        return llm.chat(messages, tools)
    except Exception as e:  # noqa: BLE001
        if est_limite_debit(e):
            raise DemoSollicitee(config.MESSAGE_DEMO_SOLLICITEE) from e
        raise
