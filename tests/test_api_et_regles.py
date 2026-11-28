"""Route /api/chat (SSE) et contrôles du § 13 de CLAUDE.md réalisables sans réseau."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import index
from api.core import ratelimit, session

RACINE = Path(__file__).resolve().parent.parent


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(ratelimit, "verifier_visiteur", lambda s, ip: None)
    monkeypatch.setattr(ratelimit, "verifier_quota_llm", lambda b: None)
    monkeypatch.setattr(ratelimit, "journaliser", lambda *a, **k: None)
    return TestClient(index.app)


def test_chat_sans_persona_refuse(client):
    assert client.post("/api/chat", json={"message": "bonjour"}).status_code == 401


def test_chat_sse(client, monkeypatch):
    vu = {}

    def faux_run(sess, message, historique=None):
        vu["id_ca"] = sess.id_ca
        yield {"type": "reponse", "texte": "ok"}
        yield {"type": "fin", "tokens": 10, "appels_llm": 1}

    monkeypatch.setattr(index.agent, "run", faux_run)
    client.cookies.set(session.NOM_COOKIE, session.creer("CA02"))
    r = client.post("/api/chat", json={"message": "clients ?"})
    evts = [json.loads(x[6:]) for x in r.text.split("\n\n") if x.startswith("data: ")]
    assert [e["type"] for e in evts] == ["reponse", "fin"] and vu["id_ca"] == "CA02"
    assert r.headers["x-robots-tag"].startswith("noindex")


def test_chat_quota(client, monkeypatch):
    monkeypatch.setattr(ratelimit, "verifier_quota_llm", lambda b: "Démo très sollicitée")
    client.cookies.set(session.NOM_COOKIE, session.creer("CA02"))
    r = client.post("/api/chat", json={"message": "clients ?"})
    assert '"code": "quota"' in r.text


def test_llm_copie_conforme():
    original = RACINE.parent / "Projet_H_conformite" / "src" / "llm.py"
    if not original.exists():
        pytest.skip("chatbot de conformité absent de cette machine")
    assert (RACINE / "api/core/llm.py").read_bytes() == original.read_bytes()


def _fichiers_api():
    return [p for p in (RACINE / "api").rglob("*.py")]


def test_aucun_autre_client_llm():
    for p in _fichiers_api():
        if p.name != "llm.py":
            assert not re.search(r"OpenAI\(|Anthropic\(", p.read_text(encoding="utf-8")), p


def test_aucun_siren_en_dur():
    for p in _fichiers_api():
        assert not re.search(r"\b[0-9]{9}([0-9]{5})?\b", p.read_text(encoding="utf-8")), p


def test_aucune_mutuelle_reelle():
    motif = re.compile(r"harmonie|vyv|mgen|malakoff|ag2r|apicil", re.I)
    for p in [*_fichiers_api(), RACINE / ".env.example"]:
        assert not motif.search(p.read_text(encoding="utf-8")), p


def test_quota_reserve_l_estimation_pas_le_budget_maximal(monkeypatch):
    # Cas observé : une demande de 2 803 tokens bloquait la suivante pendant une minute (2 803 + 6 000 > 8 000).
    from api.core import config

    monkeypatch.setattr(ratelimit, "consommation_llm", lambda s: (2803, 1) if s == 60 else (20000, 10))
    assert ratelimit.verifier_quota_llm(config.LLM_BUDGET_TOKENS_JOUR) is None
    monkeypatch.setattr(ratelimit, "consommation_llm", lambda s: (5000, 2) if s == 60 else (20000, 10))
    assert ratelimit.verifier_quota_llm(config.LLM_BUDGET_TOKENS_JOUR) == config.MESSAGE_DEMO_SOLLICITEE
