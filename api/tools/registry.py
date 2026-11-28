"""Registre des outils : schémas (format OpenAI, descriptions courtes pour tenir le budget de tokens),
appel avec `id_ca` injecté par la session, et compactage des sorties renvoyées au LLM."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from api.core import config
from api.tools import portefeuille

_FAM = {"type": "array", "items": {"type": "string", "enum": list(portefeuille.FAMILLES)}}
_LISTE = {"type": "array", "items": {"type": "string"}}

SCHEMAS: dict[str, dict] = {
    "search_portefeuille": {
        "description": "Recherche filtrée dans le portefeuille (ou statut=prospect_froid : Sirene hors CRM). "
        "Renvoie count, lignes, sql. Temps = estimation haversine.",
        "parameters": {
            "type": "object",
            "properties": {
                "statut": {"type": "array", "items": {"type": "string", "enum": sorted(portefeuille.STATUTS)}},
                "familles_detenues": _FAM,
                "familles_absentes": _FAM,
                "secteurs": _LISTE,
                "naf": _LISTE,
                "communes": _LISTE,
                "departements": _LISTE,
                "nom": {"type": "string", "description": "partie de la raison sociale"},
                "effectif_min": {"type": "integer"},
                "effectif_max": {"type": "integer"},
                "depart": {"type": "string", "enum": ["agence", "domicile"]},
                "rayon_km": {"type": "number"},
                "temps_max_min": {"type": "number"},
                "echeance_dans_j": {"type": "integer"},
                "sans_contact_depuis_j": {"type": "integer"},
                "limit": {"type": "integer"},
            },
        },
    },
    "get_fiche_entreprise": {
        "description": "Fiche d'un compte : identité Sirene, contrats (actif), interactions, alertes, horaires.",
        "parameters": {"type": "object", "properties": {"siren": {"type": "string"}, "id_compte": {"type": "string"}}},
    },
    "sql_query": {
        "description": "Un seul SELECT/WITH en lecture seule sur les vues agent.* (si search_portefeuille ne suffit pas).",
        "parameters": {"type": "object", "properties": {"requete": {"type": "string"}}, "required": ["requete"]},
    },
    "describe_schema": {
        "description": "Liste des vues agent.* et de leurs colonnes.",
        "parameters": {"type": "object", "properties": {}},
    },
}

FONCTIONS: dict[str, Callable[..., dict]] = {
    "search_portefeuille": portefeuille.search_portefeuille,
    "get_fiche_entreprise": portefeuille.get_fiche_entreprise,
    "sql_query": lambda id_ca, requete="": portefeuille.sql_query(requete, id_ca),
    "describe_schema": portefeuille.describe_schema,
}


def schemas(noms: list[str]) -> list[dict]:
    return [{"type": "function", "function": {"name": n, **SCHEMAS[n]}} for n in noms if n in SCHEMAS]


def call(nom: str, arguments: dict | None, id_ca: str) -> dict:
    """Appelle un outil. `id_ca` vient TOUJOURS de la session : toute valeur fournie par le LLM est ignorée."""
    if nom not in FONCTIONS:
        return {"error": f"Outil inconnu : {nom}"}
    args = {k: v for k, v in (arguments or {}).items() if k in SCHEMAS[nom]["parameters"]["properties"]}
    try:
        return FONCTIONS[nom](id_ca=id_ca, **args)
    except TypeError as e:
        return {"error": f"Arguments invalides pour {nom} : {e}"}
    except Exception as e:  # noqa: BLE001 — contrat : les erreurs reviennent en dict, jamais levées
        return {"error": f"{nom} a échoué : {str(e).splitlines()[0][:200]}"}


def _sans_coord(r: Any) -> Any:
    if isinstance(r, dict):
        return {k: v for k, v in r.items() if k not in ("lat", "lon") and v is not None}
    return r


def pour_llm(sortie: dict) -> str:
    """Version compacte d'une sortie d'outil : peu de lignes, sans coordonnées ni NULL, tronquée en caractères.
    La sortie complète part vers l'interface (carte, liste), pas vers le LLM."""
    s = dict(sortie)
    if "error" not in s:
        s.pop("sql", None)  # la preuve SQL est affichée dans l'interface, inutile de la renvoyer au LLM
    for cle in ("lignes", "etablissements", "interactions", "contrats"):
        if isinstance(s.get(cle), list):
            lignes = s[cle]
            s[cle] = [_sans_coord(r) for r in lignes[: config.MAX_LIGNES_OUTIL_LLM]]
            if len(lignes) > config.MAX_LIGNES_OUTIL_LLM:
                s[f"{cle}_non_montrees"] = len(lignes) - config.MAX_LIGNES_OUTIL_LLM

    # Trop long : on retire des lignes (jamais de coupe au milieu du JSON, que le modèle ne saurait pas relire).
    def dumps() -> str:
        return json.dumps(s, ensure_ascii=False, separators=(",", ":"), default=str)

    texte = dumps()
    for cle in ("lignes", "etablissements", "interactions", "contrats"):
        while len(texte) > config.MAX_SORTIE_OUTIL and isinstance(s.get(cle), list) and s[cle]:
            s[cle].pop()
            s[f"{cle}_non_montrees"] = s.get(f"{cle}_non_montrees", 0) + 1
            texte = dumps()
    if len(texte) > config.MAX_SORTIE_OUTIL:
        # Dernier recours : on raccourcit les longues chaînes, le JSON reste valide.
        s = {k: (v[:200] + "…" if isinstance(v, str) and len(v) > 200 else v) for k, v in s.items()}
        texte = dumps()
    return texte


def synthese(sortie: dict | None) -> str:
    """Synthèse déterministe d'une sortie d'outil, utilisée quand le LLM ne rédige pas de réponse.
    Ne reprend que ce que l'outil a renvoyé (aucun chiffre calculé ici)."""
    if not sortie or sortie.get("error"):
        return "Je n'ai pas pu obtenir de résultat exploitable. Reformulez la demande, par exemple avec une commune ou un secteur."
    lignes = sortie.get("lignes") or []
    total = sortie.get("count", len(lignes))
    if not lignes:
        return "Aucun compte ne correspond à cette demande dans votre portefeuille."
    noms = [f"{r.get('raison_sociale')} ({r.get('commune')})" for r in lignes[:5] if r.get("raison_sociale")]
    suite = f" et {total - len(noms)} autre(s)" if isinstance(total, int) and total > len(noms) else ""
    return (
        f"{total} compte(s) trouvé(s) : {', '.join(noms)}{suite}. "
        "Le détail (échéances, contrats, distances estimées) est sur la carte et dans la feuille de route."
    )
