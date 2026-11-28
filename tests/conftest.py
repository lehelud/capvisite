"""Tests sans réseau : LLM en mock (llm.chat remplacé par un script), base remplacée par des faux."""

import os

os.environ["LLM_BACKEND"] = "mock"
os.environ.setdefault("SESSION_SECRET", "secret-de-test-uniquement")
os.environ.setdefault("DATABASE_URL", "")

import pytest  # noqa: E402

from api.core import db  # noqa: E402

REGLES = {"max_resultats_recherche": 50.0, "coef_detour": 1.3, "vitesse_moyenne_kmh": 45.0}


@pytest.fixture(autouse=True)
def regles(monkeypatch):
    monkeypatch.setattr(db, "regle", lambda cle: REGLES[cle])
    monkeypatch.setattr(db, "meta", lambda cle: {"date_reference": "2026-12-01", "millesime_sirene": "test"}.get(cle))
