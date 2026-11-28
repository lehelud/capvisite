"""Registre des outils : schémas (format OpenAI, descriptions courtes pour tenir le budget de tokens),
appel avec `id_ca` injecté par la session, et compactage des sorties renvoyées au LLM."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from api.core import config
from api.tools import portefeuille

# Pas d'« enum » : Groq rejette tout l'appel (400) si le modèle écrit « santé » au lieu de « sante_collective ».
# Les valeurs attendues sont décrites, et normalisées côté serveur (portefeuille.normaliser_*).
_FAM = {
    "type": "array",
    "items": {"type": "string"},
    "description": "codes : " + ", ".join(portefeuille.FAMILLES),
}
_LISTE = {"type": "array", "items": {"type": "string"}}

SCHEMAS: dict[str, dict] = {
    "search_portefeuille": {
        "description": "Recherche filtrée dans le portefeuille (ou statut=prospect_froid : Sirene hors CRM). "
        "Renvoie count, lignes, sql. Temps = estimation haversine.",
        "parameters": {
            "type": "object",
            "properties": {
                "statut": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "valeurs : " + ", ".join(sorted(portefeuille.STATUTS)),
                },
                "familles_detenues": _FAM,
                "familles_absentes": _FAM,
                "secteurs": _LISTE,
                "naf": _LISTE,
                "communes": _LISTE,
                "departements": _LISTE,
                "nom": {"type": "string", "description": "partie de la raison sociale"},
                "effectif_min": {"type": "integer"},
                "effectif_max": {"type": "integer"},
                "depart": {"type": "string", "description": "agence (défaut) ou domicile"},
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


def _nullable(parametres: dict) -> dict:
    """Rend les paramètres FACULTATIFS nullables : gpt-oss remplit souvent les champs inutiles avec null, et Groq
    rejette alors l'appel (400 « tool call validation failed ») si le schéma ne l'autorise pas."""
    requis = set(parametres.get("required", []))
    props = {}
    for nom, p in parametres.get("properties", {}).items():
        p = dict(p)
        if nom not in requis and isinstance(p.get("type"), str):
            p["type"] = [p["type"], "null"]
            if "enum" in p:
                p["enum"] = [*p["enum"], None]
        props[nom] = p
    return {**parametres, "properties": props}


def schemas(noms: list[str]) -> list[dict]:
    return [
        {"type": "function", "function": {"name": n, **SCHEMAS[n], "parameters": _nullable(SCHEMAS[n]["parameters"])}}
        for n in noms
        if n in SCHEMAS
    ]


def call(nom: str, arguments: dict | None, id_ca: str) -> dict:
    """Appelle un outil. `id_ca` vient TOUJOURS de la session : toute valeur fournie par le LLM est ignorée."""
    if nom not in FONCTIONS:
        return {"error": f"Outil inconnu : {nom}"}
    # Arguments inconnus ignorés (dont un éventuel id_ca) ; null = « non renseigné ».
    args = {
        k: v for k, v in (arguments or {}).items() if k in SCHEMAS[nom]["parameters"]["properties"] and v is not None
    }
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


COLONNES_LLM = (
    "raison_sociale",
    "commune",
    "siren",
    "libelle_tranche_entreprise",
    "statut",
    "non_attribue",
    "nb_beneficiaires_sante",
    "jours_avant_echeance",
    "jours_depuis_contact",
    "minutes_estimees",
    "geo_source",
)
FAMILLES_COURTES = {"a_sante": "santé", "a_prevoyance": "prévoyance", "a_epargne": "épargne", "a_retraite": "retraite"}


def _ligne_llm(r: Any) -> Any:
    """Ligne de portefeuille réduite à ce qui sert à rédiger : ~12 lignes tiennent dans MAX_SORTIE_OUTIL.
    Les contrats détenus deviennent une liste lisible (« santé »), pour qu'ils ne soient pas pris pour un secteur."""
    if not isinstance(r, dict) or "raison_sociale" not in r:
        return _sans_coord(r)
    out = {k: r[k] for k in COLONNES_LLM if r.get(k) not in (None, False)}
    if any(k in r for k in FAMILLES_COURTES):
        out["contrats_detenus"] = [v for k, v in FAMILLES_COURTES.items() if r.get(k)]
    if out.get("geo_source") == "insee_geoloc":
        out.pop("geo_source")
    return out


def pour_llm(sortie: dict) -> str:
    """Version compacte d'une sortie d'outil : peu de lignes et de colonnes, JSON toujours valide.
    La sortie complète part vers l'interface (carte, liste), pas vers le LLM."""
    s = dict(sortie)
    if "error" not in s:
        s.pop("sql", None)  # la preuve SQL est affichée dans l'interface, inutile de la renvoyer au LLM
        if isinstance(s.get("lignes"), list) and isinstance(s.get("count"), int):
            # Le modèle doit annoncer le total, pas compter les lignes de l'extrait.
            s = {"total_trouves": s["count"], "extrait": "les lignes ci-dessous ne sont qu'un extrait du total", **s}
    for cle in ("lignes", "etablissements", "interactions", "contrats"):
        if isinstance(s.get(cle), list):
            lignes = s[cle]
            s[cle] = [_ligne_llm(r) for r in lignes[: config.MAX_LIGNES_OUTIL_LLM]]
            if len(lignes) > config.MAX_LIGNES_OUTIL_LLM:
                s[f"{cle}_non_montrees"] = len(lignes) - config.MAX_LIGNES_OUTIL_LLM
    # Format tableau (noms de colonnes une seule fois) : environ deux fois plus de lignes dans la même taille.
    if isinstance(s.get("lignes"), list) and s["lignes"] and all(isinstance(r, dict) for r in s["lignes"]):
        colonnes: list[str] = []
        for r in s["lignes"]:
            colonnes += [k for k in r if k not in colonnes]
        s["colonnes"] = colonnes
        s["lignes"] = [[r.get(k) for k in colonnes] for r in s["lignes"]]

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
