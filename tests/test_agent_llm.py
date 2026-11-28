import time

import pytest

from api.core import agent, llm, llm_garde, session
from api.tools import registry


class Err429(Exception):
    status_code = 429

    def __init__(self, retry=None):
        super().__init__("Error code: 429 rate limit")

        class R:
            headers = {"retry-after": str(retry)} if retry is not None else {}

        self.response = R()


def script(monkeypatch, reponses):
    """Remplace llm.chat par une suite de réponses (ou d'exceptions) et compte des tokens fictifs."""
    appels = []

    def faux(messages, tools=None):
        appels.append({"messages": list(messages), "tools": tools})
        llm.usage().calls += 1
        llm.usage().prompt_tokens += 500
        r = reponses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(llm, "chat", faux)
    return appels


# ----------------------------------------------------------------------------- llm_garde
def test_429_une_seule_attente_puis_succes(monkeypatch):
    script(monkeypatch, [Err429(retry=2), llm.LLMResponse("ok")])
    attentes = []
    r = llm_garde.chat([], None, budget_tokens=6000, echeance=time.time() + 60, attendre=attentes.append)
    assert r.content == "ok" and attentes == [2.0]


def test_429_deux_fois_demo_sollicitee(monkeypatch):
    script(monkeypatch, [Err429(1), Err429(1)])
    with pytest.raises(llm_garde.DemoSollicitee):
        llm_garde.chat([], None, budget_tokens=6000, echeance=time.time() + 60, attendre=lambda s: None)


def test_429_attente_hors_delai_abandon_immediat(monkeypatch):
    script(monkeypatch, [Err429(15)])
    attentes = []
    with pytest.raises(llm_garde.DemoSollicitee):
        llm_garde.chat([], None, budget_tokens=6000, echeance=time.time() + 3, attendre=attentes.append)
    assert attentes == []


def test_budget_tokens(monkeypatch):
    llm.reset_usage()
    llm.usage().prompt_tokens = 6000
    with pytest.raises(llm_garde.BudgetDepasse):
        llm_garde.chat([], None, budget_tokens=6000, echeance=time.time() + 60)


# ----------------------------------------------------------------------------- agent
@pytest.mark.parametrize(
    "message,attendu",
    [
        ("Trouve-moi des prospects BTP de plus de 50 salariés", "RECHERCHER"),
        ("Prépare ma tournée de jeudi autour de Vannes", "CONSTRUIRE_JOUR"),
        ("Planifie ma semaine du 7 décembre", "CONSTRUIRE_SEMAINE"),
        ("Retire Boulangeries Kerlann et recalcule", "MODIFIER"),
        ("Pourquoi as-tu mis Atelier Morvan en premier ?", "EXPLIQUER"),
    ],
)
def test_intention(message, attendu):
    assert agent.intention(message) == attendu


def test_agent_recherche_outil_puis_synthese(monkeypatch):
    appels = script(
        monkeypatch,
        [
            llm.LLMResponse(
                None,
                [{"id": "t1", "name": "search_portefeuille", "arguments": {"statut": ["client"], "id_ca": "CA06"}}],
            ),
            llm.LLMResponse("3 clients trouvés : …"),
        ],
    )
    vu = {}
    monkeypatch.setitem(
        registry.FONCTIONS,
        "search_portefeuille",
        lambda id_ca, **k: (
            vu.update(id_ca=id_ca, **k)
            or {"count": 3, "lignes": [{"raison_sociale": "X", "lat": 1, "lon": 2}], "sql": "SELECT"}
        ),
    )
    evts = list(agent.run(agent.Session("CA01", "s1"), "Quels clients sans prévoyance ?"))
    types = [e["type"] for e in evts]
    assert types[-2:] == ["reponse", "fin"] and "resultats" in types and "outil" in types
    assert vu["id_ca"] == "CA01"  # jamais l'id_ca proposé par le LLM
    assert evts[-2]["texte"] == "3 clients trouvés : …"  # espace insécable normalisé
    assert evts[-1]["appels_llm"] == 2
    noms = {t["function"]["name"] for t in appels[0]["tools"]}
    assert noms == set(agent.OUTILS["RECHERCHER"])  # seuls les outils de l'intention


def test_agent_ne_rejoue_pas_un_appel_identique_et_synthetise_si_reponse_vide(monkeypatch):
    # Cas observé en ligne : le modèle relance trois fois la même recherche puis répond vide.
    meme = {"id": "t", "name": "search_portefeuille", "arguments": {"statut": ["client"]}}
    script(
        monkeypatch,
        [
            llm.LLMResponse(None, [dict(meme, id="t1")]),
            llm.LLMResponse(None, [dict(meme, id="t2")]),
            llm.LLMResponse(None, [dict(meme, id="t3")]),
            llm.LLMResponse(""),
        ],
    )
    executions = []
    monkeypatch.setitem(
        registry.FONCTIONS,
        "search_portefeuille",
        lambda id_ca, **k: (
            executions.append(k)
            or {
                "count": 2,
                "lignes": [
                    {"raison_sociale": "A", "commune": "VANNES", "siren": "x"},
                    {"raison_sociale": "B", "commune": "AURAY"},
                ],
            }
        ),
    )
    evts = list(agent.run(agent.Session("CA01", "s1"), "Quels clients ?"))
    assert len(executions) == 1  # exécuté une seule fois
    assert sum(e["type"] == "outil" for e in evts) == 1
    assert evts[-2]["type"] == "reponse" and evts[-2]["texte"].startswith("2 compte(s) trouvé(s) : A (VANNES)")


def test_completer_effectifs_non_renseignes():
    sortie = {
        "effectif_non_renseigne": ["DLB", "TB QUIMPER"],
        "repartition_effectif": {"dans_la_tranche_demandee": 4, "effectif_non_renseigne_a_verifier": 2},
    }
    # Cas observé en ligne : le modèle donne le décompte mais oublie les noms.
    t = agent.completer_effectifs_non_renseignes("4 dans la tranche, 2 à vérifier.", sortie)
    assert t.endswith("Effectif non renseigné, à vérifier : DLB, TB QUIMPER.")
    # Déjà cités (casse et accents ignorés) : rien n'est ajouté.
    deja = "4 dans la tranche ; à vérifier : dlb, Tb Quimper."
    assert agent.completer_effectifs_non_renseignes(deja, sortie) == deja
    assert agent.completer_effectifs_non_renseignes("x", None) == "x"


class Err400(Exception):
    status_code = 400

    def __init__(self):
        super().__init__("Error code: 400 - Tool call validation failed: parameters did not match schema")


def test_agent_reessaie_une_fois_si_arguments_refuses(monkeypatch):
    appels = script(monkeypatch, [Err400(), llm.LLMResponse("Réponse après rappel")])
    evts = list(agent.run(agent.Session("CA01", "s1"), "Clients santé sans prévoyance ?"))
    assert evts[-2] == {"type": "reponse", "texte": "Réponse après rappel"}
    assert appels[1]["messages"][-1]["content"] == agent.RAPPEL_FORMAT_OUTILS  # rappel envoyé au 2e essai


def test_agent_sans_llm_si_fonction_non_disponible(monkeypatch):
    appels = script(monkeypatch, [])
    evts = list(agent.run(agent.Session("CA01", "s1"), "Prépare ma tournée de demain"))
    assert appels == [] and evts[-2]["type"] == "reponse" and evts[-1]["tokens"] == 0


def test_agent_demo_sollicitee(monkeypatch):
    script(monkeypatch, [Err429(1), Err429(1)])
    monkeypatch.setattr(llm_garde.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm_garde, "chat", _garde_sans_attente)
    evts = list(agent.run(agent.Session("CA01", "s1"), "Quels clients ?"))
    assert any(e["type"] == "erreur" and e["code"] == "demo_sollicitee" for e in evts)


_chat_original = llm_garde.chat


def _garde_sans_attente(messages, tools, **kw):
    return _chat_original(messages, tools, attendre=lambda s: None, **kw)


# ----------------------------------------------------------------------------- session
def test_session_signee():
    jeton = session.creer("CA03")
    assert session.lire(jeton)["id_ca"] == "CA03"
    falsifie = "CA01" + jeton[4:]
    assert session.lire(falsifie) is None
    assert session.lire("n'importe quoi") is None
    with pytest.raises(ValueError):
        session.creer("CA03'; --")
