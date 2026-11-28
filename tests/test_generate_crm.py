"""Générateur du CRM simulé, testé sur des établissements SYNTHÉTIQUES (aucune donnée Sirene, aucun réseau)."""

import datetime as dt
import importlib.util
import random
import sys
from collections import Counter
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "generate_crm", Path(__file__).resolve().parent.parent / "scripts" / "generate_crm.py"
)
gc = importlib.util.module_from_spec(_spec)
sys.modules["generate_crm"] = gc  # requis par @dataclass
_spec.loader.exec_module(gc)

DATE_REF = dt.date(2026, 12, 1)
FERIES = {dt.date(2026, 12, 25), dt.date(2027, 1, 1)}
REGLES = {"seuil_echeance_j": 120.0, "seuil_ratio_sp": 1.0}
TRANCHES = {
    c: gc.Tranche(c, mi, ma, es, seg)
    for c, mi, ma, es, seg in [
        ("NN", None, None, None, None),
        ("01", 1, 2, 2, "TPE"),
        ("03", 6, 9, 8, "TPE"),
        ("11", 10, 19, 15, "PME"),
        ("21", 50, 99, 75, "PME"),
        ("32", 250, 499, 375, "ETI"),
    ]
}
CAS = [
    {"id_ca": "CA01", "departements": ["56"]},
    {"id_ca": "CA02", "departements": ["56"]},
    {"id_ca": "CA04", "departements": ["29"]},
    {"id_ca": "CA06", "departements": ["29", "56"]},
]
SECTEURS = ["BTP", "Commerce", "Industrie", "Services aux entreprises", "Hôtellerie-restauration"]


def etablissements(n=600, graine=1):
    rng = random.Random(graine)
    out = []
    for i in range(n):
        siren = f"9{i:08d}"
        dep = rng.choice(["29", "56", "35"])  # 35 hors zone : doit être ignoré
        tranche_ul = rng.choice(list(TRANCHES))  # une seule tranche par unité légale, comme dans Sirene
        for j in range(rng.choice([1, 1, 2])):
            out.append(
                {
                    "siret": f"{siren}{j:05d}",
                    "siren": siren,
                    "est_siege": j == 0 and rng.random() < 0.8,
                    "departement": dep if j == 0 else rng.choice(["29", "56"]),
                    "tranche_etab": "11",
                    "lat": 47.7,
                    "lon": -3.0,
                    "geo_source": rng.choice(["insee_geoloc", "centroide_commune"]),
                    "raison_sociale": rng.choice(["Garage du Centre", f"Entreprise {i}"]),
                    "tranche_ul": tranche_ul,
                    "secteur_regroupe": rng.choice(SECTEURS),
                }
            )
    return out


@pytest.fixture(scope="module")
def res():
    return gc.generer(etablissements(), CAS, TRANCHES, DATE_REF, REGLES, FERIES, seed=42, n=300)


def test_deterministe(res):
    autre = gc.generer(etablissements(), CAS, TRANCHES, DATE_REF, REGLES, FERIES, seed=42, n=300)
    assert autre.tables == res.tables
    variante = gc.generer(etablissements(), CAS, TRANCHES, DATE_REF, REGLES, FERIES, seed=7, n=300)
    assert variante.tables["comptes"] != res.tables["comptes"]


def test_un_compte_par_siren_dans_la_zone(res):
    comptes = res.tables["comptes"]
    assert len(comptes) == 300 and len({c["siren"] for c in comptes}) == 300
    zone = {e["siret"]: e["departement"] for e in etablissements()}
    assert all(zone[c["siret_visite"]] in {"29", "56"} for c in comptes)


def test_repartition_et_cloisonnement(res):
    comptes = res.tables["comptes"]
    part = Counter(c["statut"] for c in comptes)
    assert 0.25 < part["client"] / 300 < 0.45 and 0.45 < part["prospect"] / 300 < 0.65
    deps = {ca["id_ca"]: set(ca["departements"]) for ca in CAS}
    zone = {e["siret"]: e["departement"] for e in etablissements()}
    for c in comptes:
        if c["id_ca"] is None:
            assert c["statut"] == "prospect"  # seuls des prospects sont non attribués
        else:
            assert zone[c["siret_visite"]] in deps[c["id_ca"]]  # CA du bon département


def test_contrats_coherents(res):
    tranche = {c["id_compte"]: c for c in res.tables["comptes"]}
    statut = {c["id_compte"]: c["statut"] for c in res.tables["comptes"]}
    siren_tranche = {e["siren"]: e["tranche_ul"] for e in etablissements()}
    for ct in res.tables["contrats"]:
        t = TRANCHES[siren_tranche[tranche[ct["id_compte"]]["siren"]]]
        if t.effectif_max is not None:
            assert ct["nb_beneficiaires"] <= t.effectif_max  # jamais au-dessus de la tranche Insee
        assert ct["date_echeance"] >= ct["date_effet"] and ct["date_echeance"] >= DATE_REF
        assert statut[ct["id_compte"]] in ("client", "ancien_client")
        if statut[ct["id_compte"]] == "ancien_client":
            assert ct["date_resiliation"] is not None and ct["date_resiliation"] <= DATE_REF


def test_interlocuteurs_sans_nom(res):
    assert all(
        set(i) == {"id_interlocuteur", "id_compte", "fonction", "decideur"} for i in res.tables["interlocuteurs"]
    )
    assert all(i["fonction"] in gc.FONCTIONS for i in res.tables["interlocuteurs"])


def test_alertes_neutres(res):
    assert {a["type"] for a in res.tables["alertes"]} <= {
        "echeance_proche",
        "sp_eleve",
        "demande_devis",
        "evolution_effectif",
        "changement_interlocuteur",
    }


def test_rdv_faisables(res):
    horaires = {}
    for h in res.tables["horaires_visite"]:
        horaires.setdefault((h["id_compte"], h["jour_semaine"]), []).append((h["debut"], h["fin"]))
    indispo = {i["id_ca"]: i["debut"].date() for i in res.tables["indisponibilites_ca"]}
    assert res.tables["rdv"]
    for r in res.tables["rdv"]:
        jour = r["debut"].date()
        assert jour > DATE_REF and jour.isoweekday() <= 5 and jour not in FERIES and jour != indispo[r["id_ca"]]
        assert any(
            d <= r["debut"].time() and r["fin"].time() <= f for d, f in horaires[(r["id_compte"], jour.isoweekday())]
        )


def test_pieges_au_manifeste(res):
    p = res.manifeste["pieges"]
    for cle in ("effectif_non_renseigne", "ferme_mercredi", "apres_midi_seulement", "homonymes"):
        assert p[cle]["nombre"] > 0, cle
    ferme = set(p["ferme_mercredi"]["exemples"])
    assert not any(h["id_compte"] in ferme and h["jour_semaine"] == 3 for h in res.tables["horaires_visite"])
