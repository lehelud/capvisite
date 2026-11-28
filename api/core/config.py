"""Paramètres lus dans l'environnement (Vercel).

- Les seuils MÉTIER (durées de visite, poids, amplitude…) sont dans ref.regles_metier, jamais ici.
- Les quotas du fournisseur LLM (Groq, plan gratuit) sont ici, en variables d'environnement : ils dépendent du
  compte Groq et du modèle, pas du métier, et db/ n'en contient pas. Valeurs à recopier depuis la console Groq.
"""

from __future__ import annotations

import os
from pathlib import Path


def _charger_env_local() -> None:
    """En local seulement : lit .env.local puis .env (KEY=VALUE) sans écraser les variables déjà définies.
    Sur Vercel (variable VERCEL présente), les variables viennent du tableau de bord et ce fichier n'est pas lu.
    Doit s'exécuter avant l'import de llm.py, qui lit LLM_* au chargement : api/index.py importe config en premier."""
    if os.getenv("VERCEL"):
        return
    racine = Path(__file__).resolve().parents[2]
    for nom in (".env.local", ".env"):
        fichier = racine / nom
        if not fichier.is_file():
            continue
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            ligne = ligne.strip()
            if not ligne or ligne.startswith("#") or "=" not in ligne:
                continue
            cle, valeur = ligne.split("=", 1)
            os.environ.setdefault(cle.strip(), valeur.strip().strip('"').strip("'"))


_charger_env_local()


def _int(nom: str, defaut: str) -> int:
    return int(os.getenv(nom, defaut))


def _float(nom: str, defaut: str) -> float:
    return float(os.getenv(nom, defaut))


DATABASE_URL = os.getenv("DATABASE_URL", "")
SESSION_SECRET = os.getenv("SESSION_SECRET", "")
ORS_API_KEY = os.getenv("ORS_API_KEY", "")

# Boucle agent (technique)
AGENT_MAX_ETAPES = _int("AGENT_MAX_ETAPES", "4")
AGENT_BUDGET_S = _float("AGENT_BUDGET_S", "50")  # bien sous la limite Hobby (300 s) ; cible < 15 s / 30 s
MAX_LONGUEUR_MESSAGE = _int("MAX_LONGUEUR_MESSAGE", "1000")
MAX_SORTIE_OUTIL = _int("MAX_SORTIE_OUTIL", "3000")  # caractères d'une sortie d'outil renvoyés au LLM
MAX_LIGNES_OUTIL_LLM = _int("MAX_LIGNES_OUTIL_LLM", "12")  # lignes montrées au LLM ; la carte reçoit tout

# Budget de tokens PAR DEMANDE (prompt + complétion, tous appels confondus)
LLM_BUDGET_TOKENS_JOUR = _int("LLM_BUDGET_TOKENS_JOUR", "6000")
LLM_BUDGET_TOKENS_SEMAINE = _int("LLM_BUDGET_TOKENS_SEMAINE", "15000")
LLM_BUDGET_TOKENS_AUTRE = _int("LLM_BUDGET_TOKENS_AUTRE", "6000")  # recherche, explication, modification

# Quotas de l'organisation chez le fournisseur (Groq gratuit, ordre de grandeur pour openai/gpt-oss-120b)
LLM_QUOTA_TOKENS_MIN = _int("LLM_QUOTA_TOKENS_MIN", "8000")
LLM_QUOTA_TOKENS_JOUR = _int("LLM_QUOTA_TOKENS_JOUR", "200000")
LLM_QUOTA_REQUETES_MIN = _int("LLM_QUOTA_REQUETES_MIN", "30")
LLM_QUOTA_REQUETES_JOUR = _int("LLM_QUOTA_REQUETES_JOUR", "1000")
# Consommation habituelle d'une demande (mesurée : ~3 000 tokens pour une recherche), réservée sur le quota
# avant d'appeler le LLM. Le budget maximal par demande (ci-dessus) reste la limite dure.
LLM_TOKENS_ESTIMES_DEMANDE = _int("LLM_TOKENS_ESTIMES_DEMANDE", "3500")

# Erreur 429 : une seule attente (retry-after), puis message « démo très sollicitée »
LLM_ATTENTE_429_DEFAUT_S = _float("LLM_ATTENTE_429_DEFAUT_S", "5")
LLM_ATTENTE_429_MAX_S = _float("LLM_ATTENTE_429_MAX_S", "20")

# Limites par visiteur (démo publique)
LIMITE_MESSAGES_SESSION_HEURE = _int("LIMITE_MESSAGES_SESSION_HEURE", "20")
LIMITE_MESSAGES_IP_JOUR = _int("LIMITE_MESSAGES_IP_JOUR", "60")

SOURCE_SIRENE = "Insee, Sirene"
SOURCE_MIXTE = "Insee Sirene (réel) + CRM simulé"
MESSAGE_DEMO_SOLLICITEE = "Démo très sollicitée, réessayez dans une minute."
