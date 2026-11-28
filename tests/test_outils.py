import json

import pytest

from api.core import config, db
from api.tools import portefeuille, registry


def test_recherche_multi_equipement():
    sql, p, avert = portefeuille.construire_recherche(
        {
            "statut": ["client"],
            "familles_detenues": ["sante_collective"],
            "familles_absentes": ["prevoyance_collective"],
            "secteurs": ["BTP"],
            "echeance_dans_j": 120,
        },
        "CA01",
    )
    assert "FROM agent.comptes x" in sql and "x.a_sante" in sql and "NOT x.a_prevoyance" in sql
    assert p == [["client"], 120, ["BTP"]]
    assert avert is None
    assert db.verifier_requete(sql.replace("%s", "NULL")) is None  # le SQL généré respecte le garde-fou


def test_effectif_non_renseigne_garde_et_signale():
    sql, p, _ = portefeuille.construire_recherche({"effectif_min": 50}, "CA01")
    assert "effectif_estime_entreprise IS NULL" in sql
    assert "effectif_non_renseigne" in sql
    assert p == [50]


def test_prospect_froid():
    sql, _, avert = portefeuille.construire_recherche(
        {"statut": "prospect_froid", "familles_absentes": ["sante_collective"], "temps_max_min": 30}, "CA01"
    )
    assert "agent.univers_prospection" in sql and "a_sante" not in sql
    assert "vitesse_moyenne_kmh" in sql and "coef_detour" in sql  # lus dans regles_metier, pas en dur
    assert avert


@pytest.mark.parametrize(
    "filtres",
    [
        {"statut": ["client", "prospect_froid"]},
        {"statut": ["inconnu"]},
        {"familles_absentes": ["auto"]},
        {"depart": "gare"},
    ],
)
def test_filtres_invalides(filtres):
    with pytest.raises(ValueError):
        portefeuille.construire_recherche(filtres, "CA01")


def test_vocabulaire_courant_normalise():
    # Cas observé : le modèle envoie « santé » au lieu de « sante_collective » ; Groq rejetait l'appel (enum).
    sql, p, _ = portefeuille.construire_recherche(
        {
            "statut": ["Clients"],
            "familles_detenues": ["santé"],
            "familles_absentes": ["Prévoyance"],
            "depart": "Agence",
        },
        "CA01",
    )
    assert "x.a_sante" in sql and "NOT x.a_prevoyance" in sql and p[0] == ["client"]
    assert portefeuille.normaliser_statut("anciens clients") == "ancien_client"
    assert portefeuille.normaliser_famille("épargne") == "epargne_salariale"
    schema = registry.schemas(["search_portefeuille"])[0]["function"]["parameters"]["properties"]
    assert "enum" not in schema["familles_detenues"]["items"] and "enum" not in schema["statut"]["items"]


def test_limite_plafonnee_par_regle():
    sql, _, _ = portefeuille.construire_recherche({"limit": 10_000}, "CA01")
    assert sql.rstrip().endswith("LIMIT 50")


def test_search_signale_nn_et_homonymes(monkeypatch):
    lignes = [
        {
            "raison_sociale": "Garage du Centre",
            "commune": "Vannes",
            "siren": "A",
            "total": 3,
            "effectif_non_renseigne": False,
        },
        {
            "raison_sociale": "GARAGE DU CENTRE",
            "commune": "Quimper",
            "siren": "B",
            "total": 3,
            "effectif_non_renseigne": True,
        },
        {"raison_sociale": "Atelier", "commune": "Lorient", "siren": "C", "total": 3, "effectif_non_renseigne": False},
    ]
    monkeypatch.setattr(db, "lire", lambda *a, **k: lignes)
    out = portefeuille.search_portefeuille("CA01", nom="garage")
    assert out["count"] == 3
    assert out["effectif_non_renseigne"] == ["GARAGE DU CENTRE"]
    assert out["homonymes"][0]["communes"] == ["Vannes", "Quimper"]


def test_filtre_effectif_repartit_les_non_renseignes(monkeypatch):
    # Cas observé : 12 comptes trouvés, 9 à effectif non renseigné, le LLM n'en annonçait que 3.
    lignes = [
        {"raison_sociale": f"E{i}", "total": 12, "total_effectif_non_renseigne": 9, "effectif_non_renseigne": i >= 3}
        for i in range(12)
    ]
    monkeypatch.setattr(db, "lire", lambda *a, **k: lignes)
    out = portefeuille.search_portefeuille("CA04", statut=["prospect"], effectif_min=50, temps_max_min=30)
    assert out["repartition_effectif"] == {"dans_la_tranche_demandee": 3, "effectif_non_renseigne_a_verifier": 9}
    assert len(out["effectif_non_renseigne"]) == 9
    sql, _, _ = portefeuille.construire_recherche({"effectif_min": 50}, "CA04")
    assert "FILTER (WHERE x.effectif_estime_entreprise IS NULL) OVER ()" in sql
    # Sans filtre d'effectif, pas de répartition.
    assert "repartition_effectif" not in portefeuille.search_portefeuille("CA04", statut=["prospect"])


def test_fiche_compte_autre_ca_invisible(monkeypatch):
    monkeypatch.setattr(db, "lire", lambda *a, **k: [])
    out = portefeuille.get_fiche_entreprise("CA01", siren="123456789")
    assert "error" in out and "portefeuille" in out["error"]


def test_fiche_contrat_resilie_non_detenu(monkeypatch):
    def faux(requete, params=None, id_ca=None):
        if "agent.comptes" in requete:
            return [
                {
                    "id_compte": "C1",
                    "siren": "123456789",
                    "raison_sociale": "X",
                    "statut": "client",
                    "libelle_tranche_entreprise": None,
                }
            ]
        if "agent.contrats" in requete:
            return [
                {"famille": "sante_collective", "actif": True},
                {"famille": "prevoyance_collective", "actif": False},
            ]
        return []

    monkeypatch.setattr(db, "lire", faux)
    out = portefeuille.get_fiche_entreprise("CA01", siren="123456789")
    assert out["familles_detenues"] == ["sante_collective"]
    assert "prevoyance_collective" in out["familles_absentes"]
    assert out["effectif"].startswith("effectif non renseigné")


def test_registry_injecte_id_ca_de_session(monkeypatch):
    vu = {}
    monkeypatch.setitem(
        registry.FONCTIONS, "get_fiche_entreprise", lambda id_ca, **k: vu.update(id_ca=id_ca, **k) or {}
    )
    registry.call("get_fiche_entreprise", {"siren": "123456789", "id_ca": "CA06"}, "CA01")
    assert vu == {"id_ca": "CA01", "siren": "123456789"}


def test_parametres_facultatifs_nullables_et_null_ignore(monkeypatch):
    # Cas observé : gpt-oss envoie "rayon_km": null et Groq rejette l'appel si le schéma ne l'autorise pas.
    p = registry.schemas(["search_portefeuille", "sql_query"])
    props = p[0]["function"]["parameters"]["properties"]
    assert props["rayon_km"]["type"] == ["number", "null"] and props["depart"]["type"] == ["string", "null"]
    assert p[1]["function"]["parameters"]["properties"]["requete"]["type"] == "string"  # requis : pas null
    vu = {}
    monkeypatch.setitem(registry.FONCTIONS, "search_portefeuille", lambda id_ca, **k: vu.update(k) or {})
    registry.call("search_portefeuille", {"effectif_min": 50, "rayon_km": None, "nom": None}, "CA01")
    assert vu == {"effectif_min": 50}


def test_registry_erreur_en_dict():
    assert "error" in registry.call("outil_absent", {}, "CA01")


def test_pour_llm_compacte():
    sortie = {
        "count": 40,
        "sql": "SELECT …",
        "lignes": [{"raison_sociale": f"E{i}", "lat": 1.0, "lon": 2.0, "x": None} for i in range(40)],
    }
    d = json.loads(registry.pour_llm(sortie))
    assert len(d["lignes"]) == config.MAX_LIGNES_OUTIL_LLM and "lat" not in d.get("colonnes", []) and "sql" not in d
    assert d["lignes_non_montrees"] == 40 - config.MAX_LIGNES_OUTIL_LLM


def test_pour_llm_reste_du_json_valide_quand_trop_long():
    longue = "X" * 400
    sortie = {"count": 12, "lignes": [{"raison_sociale": f"{longue}{i}", "commune": "VANNES"} for i in range(12)]}
    texte = registry.pour_llm(sortie)
    d = json.loads(texte)  # jamais coupé au milieu
    assert len(texte) <= config.MAX_SORTIE_OUTIL
    assert len(d["lignes"]) < 12 and d["lignes_non_montrees"] == 12 - len(d["lignes"])


def test_pour_llm_garde_tout_l_extrait_et_le_total():
    # Cas observé en ligne : 11 comptes trouvés, le LLM n'en voyait que 2 et annonçait « deux clients ».
    ligne = {
        "id_compte": "C00001",
        "siren": "123456789",
        "siret": "12345678900011",
        "raison_sociale": "ENVIRONNEMENT BOIS CONSTRUCTION",
        "commune": "GRAND-CHAMP",
        "libelle_naf": "Construction d'autres bâtiments",
        "secteur_regroupe": "BTP",
        "libelle_tranche_entreprise": "20 à 49 salariés",
        "segment": "PME",
        "statut": "client",
        "non_attribue": False,
        "a_sante": True,
        "a_prevoyance": False,
        "a_epargne": False,
        "a_retraite": False,
        "nb_beneficiaires_sante": 39,
        "jours_avant_echeance": 30,
        "jours_depuis_contact": 107,
        "geo_source": "insee_geoloc",
        "km_vol_oiseau": 13.6,
        "minutes_estimees": 24,
        "lat": 47.7,
        "lon": -2.8,
    }
    d = json.loads(registry.pour_llm({"count": 11, "lignes": [ligne] * 11, "source": "x"}))
    assert d["total_trouves"] == 11 and len(d["lignes"]) == 11
    assert d["lignes"][0][d["colonnes"].index("contrats_detenus")] == ["santé"]
    assert "a_sante" not in d["colonnes"] and "geo_source" not in d["colonnes"]


def test_synthese_deterministe():
    s = registry.synthese(
        {
            "count": 7,
            "lignes": [{"raison_sociale": "A", "commune": "VANNES"}, {"raison_sociale": "B", "commune": "AURAY"}],
        }
    )
    assert s.startswith("7 compte(s) trouvé(s) : A (VANNES), B (AURAY) et 5 autre(s)")
    assert "Aucun compte" in registry.synthese({"count": 0, "lignes": []})
    assert "pas pu" in registry.synthese(None)
