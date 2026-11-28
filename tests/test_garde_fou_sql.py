import pytest

from api.core import db

ACCEPTEES = [
    "SELECT raison_sociale FROM agent.comptes WHERE statut = 'client'",
    "with c as (select * from agent.comptes) select count(*) from c;",
    "SELECT u.siret, round(ref.distance_km(ca.agence_lat, ca.agence_lon, u.lat, u.lon)::numeric, 1) AS km "
    "FROM agent.univers_prospection u CROSS JOIN agent.ca ca",
    "SELECT * FROM agent.comptes WHERE jours_avant_echeance <= "
    "(SELECT valeur FROM agent.regles_metier WHERE cle = 'seuil_echeance_j')",
    "SELECT raison_sociale FROM agent.comptes WHERE raison_sociale ILIKE '%crm.comptes%'",  # dans une chaîne
    "SELECT * FROM agent.comptes ORDER BY raison_sociale LIMIT 10 OFFSET 10",
]

REFUSEES = [
    "DELETE FROM crm.rdv",
    "SELECT * FROM crm.comptes",
    "SELECT * FROM sirene.etablissements",
    "SELECT * FROM ref.regles_metier",
    "SELECT * FROM agent.comptes; DROP TABLE crm.comptes",
    "SELECT set_config('app.id_ca', 'CA02', true)",
    "SELECT current_setting('app.id_ca')",
    "SELECT pg_sleep(10)",
    "SELECT * INTO app.vol FROM agent.comptes",
    "SELECT * FROM agent.comptes -- commentaire",
    "SELECT * FROM agent.comptes /* x */",
    "UPDATE agent.comptes SET statut = 'client'",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM pg_catalog.pg_roles",
    "EXPLAIN SELECT 1",
    "",
]


@pytest.mark.parametrize("q", ACCEPTEES)
def test_garde_fou_accepte(q):
    assert db.verifier_requete(q) is None


@pytest.mark.parametrize("q", REFUSEES)
def test_garde_fou_refuse(q):
    assert db.verifier_requete(q) is not None


def test_sql_query_refus_sans_toucher_la_base(monkeypatch):
    def interdit(*a, **k):
        raise AssertionError("la base ne doit pas être appelée")

    monkeypatch.setattr(db, "_lecture_cloisonnee", interdit)
    assert "error" in db.sql_query("DELETE FROM crm.rdv", "CA01")


def test_sql_query_plafonne_et_injecte_id_ca(monkeypatch):
    vu = {}

    def faux(requete, params, id_ca, role, max_lignes=None):
        vu.update(requete=requete, id_ca=id_ca, role=role)
        return [{"n": i} for i in range(51)]

    monkeypatch.setattr(db, "_lecture_cloisonnee", faux)
    out = db.sql_query("SELECT 1 AS n FROM agent.ca", "CA03")
    assert vu["id_ca"] == "CA03" and vu["role"] == db.ROLE_AGENT
    assert "LIMIT 51" in vu["requete"]
    assert out["count"] == 50 and out["tronque"] is True


def test_jsonable():
    import datetime as dt
    import decimal

    assert db.jsonable({"a": decimal.Decimal("1.5"), "d": dt.date(2026, 12, 1), "h": dt.time(8, 30)}) == {
        "a": 1.5,
        "d": "2026-12-01",
        "h": "08:30",
    }
