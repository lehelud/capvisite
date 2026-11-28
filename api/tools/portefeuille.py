"""Outils « données » : describe_schema, sql_query, search_portefeuille, get_fiche_entreprise.

Toutes les lectures passent par les vues agent.* sous le rôle capvisite_agent, avec `id_ca` injecté par la
session (jamais par le LLM). Les seuils viennent de ref.regles_metier via db.regle().
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from api.core import config, db

FAMILLES = {
    "sante_collective": "a_sante",
    "prevoyance_collective": "a_prevoyance",
    "epargne_salariale": "a_epargne",
    "retraite_collective": "a_retraite",
}
STATUTS = {"client", "prospect", "ancien_client", "prospect_froid"}
COLONNES_COMPACTES = [
    "id_compte",
    "siren",
    "siret",
    "raison_sociale",
    "commune",
    "libelle_naf",
    "secteur_regroupe",
    "libelle_tranche_entreprise",
    "segment",
    "statut",
    "non_attribue",
    "a_sante",
    "a_prevoyance",
    "a_epargne",
    "a_retraite",
    "nb_beneficiaires_sante",
    "jours_avant_echeance",
    "jours_depuis_contact",
    "geo_source",
    "km_vol_oiseau",
    "minutes_estimees",
    "lat",
    "lon",
]


# ----------------------------------------------------------------------------- describe_schema
def describe_schema(id_ca: str) -> dict:
    """Vues agent.*, colonnes, types et commentaires (lecture du catalogue, sans données)."""
    try:
        lignes = db.lire_app(
            """SELECT c.table_name AS vue, c.column_name AS colonne, c.data_type AS type,
                      col_description(format('agent.%%I', c.table_name)::regclass, c.ordinal_position) AS commentaire
               FROM information_schema.columns c
               WHERE c.table_schema = 'agent'
               ORDER BY c.table_name, c.ordinal_position"""
        )
        vues = db.lire_app(
            """SELECT c.relname AS vue, obj_description(c.oid) AS commentaire
               FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname = 'agent' AND c.relkind = 'v'"""
        )
    except Exception as e:  # noqa: BLE001
        return {"error": f"Schéma indisponible : {e}"}
    commentaires = {v["vue"]: v["commentaire"] for v in vues}
    schema: dict[str, dict] = {}
    for r in lignes:
        v = schema.setdefault(r["vue"], {"commentaire": commentaires.get(r["vue"]), "colonnes": []})
        v["colonnes"].append(r["colonne"] + (f" ({r['commentaire']})" if r["commentaire"] else ""))
    return {
        "date_reference": db.meta("date_reference"),
        "vues": {f"agent.{k}": v for k, v in schema.items()},
        "source": "catalogue Postgres (vues agent.*)",
        "count": len(schema),
    }


# ----------------------------------------------------------------------------- sql_query
def sql_query(requete: str, id_ca: str) -> dict:
    return db.sql_query(requete, id_ca)


# ----------------------------------------------------------------------------- search_portefeuille
def _liste(v: Any) -> list[str]:
    if v is None or v == "":
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(x).strip() for x in v if str(x).strip()]


def _cle(v: str) -> str:
    return unicodedata.normalize("NFKD", v.lower()).encode("ascii", "ignore").decode().strip().replace(" ", "_")


def normaliser_famille(v: str) -> str:
    """Accepte les codes (sante_collective) et le vocabulaire courant (santé, Prévoyance…). Inconnu : inchangé."""
    k = _cle(v)
    return next((code for code in FAMILLES if k == code or code.startswith(k.split("_")[0])), v)


def normaliser_statut(v: str) -> str:
    k = _cle(v).rstrip("s")
    if k.startswith("ancien"):
        return "ancien_client"
    if "froid" in k:
        return "prospect_froid"
    return k if k in STATUTS else v


def construire_recherche(f: dict, id_ca: str) -> tuple[str, list[Any], str | None]:
    """Traduit les filtres structurés en SQL paramétré sur agent.comptes ou agent.univers_prospection.

    Renvoie (sql, paramètres, avertissement). Fonction pure (hors db.regle) : testée sans base.
    Les valeurs du LLM sont normalisées (« santé » -> sante_collective, « clients » -> client) : le schéma de
    l'outil n'impose plus de liste fermée, Groq rejetant sinon tout l'appel en 400.
    """
    f = dict(f)
    for cle in ("familles_detenues", "familles_absentes"):
        f[cle] = [normaliser_famille(x) for x in _liste(f.get(cle))]
    f["statut"] = [normaliser_statut(x) for x in _liste(f.get("statut"))]
    statuts = _liste(f.get("statut"))
    inconnus = set(statuts) - STATUTS
    if inconnus:
        raise ValueError(f"statut inconnu : {sorted(inconnus)} (attendu : {sorted(STATUTS)})")
    froid = statuts == ["prospect_froid"]
    if "prospect_froid" in statuts and not froid:
        raise ValueError("prospect_froid (univers Sirene hors CRM) ne se combine pas avec d'autres statuts")
    vue = "agent.univers_prospection" if froid else "agent.comptes"
    where: list[str] = []
    p: list[Any] = []
    avert = None

    if statuts and not froid:
        where.append("x.statut = ANY(%s)")
        p.append(statuts)
    if not froid:
        for fam in _liste(f.get("familles_detenues")):
            if fam not in FAMILLES:
                raise ValueError(f"famille inconnue : {fam}")
            where.append(f"x.{FAMILLES[fam]}")
        for fam in _liste(f.get("familles_absentes")):
            if fam not in FAMILLES:
                raise ValueError(f"famille inconnue : {fam}")
            where.append(f"NOT x.{FAMILLES[fam]}")
        if f.get("echeance_dans_j") is not None:
            where.append("x.jours_avant_echeance BETWEEN 0 AND %s")
            p.append(int(f["echeance_dans_j"]))
        if f.get("sans_contact_depuis_j") is not None:
            where.append("(x.jours_depuis_contact >= %s OR x.date_dernier_contact IS NULL)")
            p.append(int(f["sans_contact_depuis_j"]))
    elif any(f.get(k) for k in ("familles_detenues", "familles_absentes", "echeance_dans_j", "sans_contact_depuis_j")):
        avert = "Filtres CRM ignorés : un prospect froid n'a aucune donnée CRM."

    if secteurs := _liste(f.get("secteurs")):
        where.append("x.secteur_regroupe ILIKE ANY(%s)")
        p.append(secteurs)
    if naf := _liste(f.get("naf")):
        where.append("x.code_naf LIKE ANY(%s)")
        p.append([n.replace("%", "") + "%" for n in naf])
    if communes := _liste(f.get("communes")):
        where.append("x.commune ILIKE ANY(%s)")
        p.append(communes)
    if deps := _liste(f.get("departements")):
        where.append("x.departement = ANY(%s)")
        p.append(deps)
    if nom := (f.get("nom") or "").strip():
        where.append("x.raison_sociale ILIKE %s")
        p.append(f"%{nom.replace('%', '')}%")

    # Effectifs : filtre sur la tranche Insee (valeur centrale). Les tranches NN (non renseignées) sont gardées
    # à part (colonne effectif_non_renseigne) pour être SIGNALÉES, pas exclues en silence ni estimées.
    eff_min, eff_max = f.get("effectif_min"), f.get("effectif_max")
    if eff_min is not None or eff_max is not None:
        cond = []
        if eff_min is not None:
            cond.append("x.effectif_estime_entreprise >= %s")
            p.append(int(eff_min))
        if eff_max is not None:
            cond.append("x.effectif_estime_entreprise <= %s")
            p.append(int(eff_max))
        where.append(f"(({' AND '.join(cond)}) OR x.effectif_estime_entreprise IS NULL)")

    # Distance depuis le point de départ du CA (agence ou domicile) : vol d'oiseau, temps ESTIMÉ (haversine).
    depart = _cle(str(f.get("depart") or "agence"))
    if depart not in ("agence", "domicile"):
        raise ValueError("depart doit valoir 'agence' ou 'domicile'")
    lat0, lon0 = ("ca.agence_lat", "ca.agence_lon") if depart == "agence" else ("ca.lat_domicile", "ca.lon_domicile")
    dist = f"ref.distance_km({lat0}, {lon0}, x.lat, x.lon)"
    minutes = (
        f"({dist} * (SELECT valeur FROM agent.regles_metier WHERE cle = 'coef_detour') * 60.0"
        " / (SELECT valeur FROM agent.regles_metier WHERE cle = 'vitesse_moyenne_kmh'))"
    )
    if f.get("rayon_km") is not None:
        where.append(f"{dist} <= %s")
        p.append(float(f["rayon_km"]))
    if f.get("temps_max_min") is not None:
        where.append(f"{minutes} <= %s")
        p.append(float(f["temps_max_min"]))

    plafond = int(db.regle("max_resultats_recherche"))
    limite = min(int(f.get("limit") or plafond), plafond)
    tri = "x.jours_avant_echeance NULLS LAST, x.raison_sociale" if not froid else "km_vol_oiseau"
    requete = (
        f"SELECT x.*, round({dist}::numeric, 1) AS km_vol_oiseau, round({minutes}::numeric) AS minutes_estimees,\n"
        f"       (x.effectif_estime_entreprise IS NULL) AS effectif_non_renseigne,\n"
        f"       count(*) OVER () AS total,\n"
        f"       count(*) FILTER (WHERE x.effectif_estime_entreprise IS NULL) OVER () AS total_effectif_non_renseigne\n"
        f"FROM {vue} x CROSS JOIN agent.ca ca\n"
        + (f"WHERE {chr(10) + '  AND '.join(where)}\n" if where else "")
        + f"ORDER BY {tri}\nLIMIT {limite}"
    )
    return requete, p, avert


def search_portefeuille(id_ca: str, **filtres: Any) -> dict:
    try:
        requete, params, avert = construire_recherche(filtres, id_ca)
        lignes = db.lire(requete, params, id_ca=id_ca)
    except ValueError as e:
        return {"error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"error": f"Recherche impossible : {str(e).splitlines()[0][:200]}"}
    total = int(lignes[0]["total"]) if lignes else 0
    nn = [r["raison_sociale"] for r in lignes if r.get("effectif_non_renseigne")]
    out = {
        "count": total,
        "renvoyes": len(lignes),
        "lignes": [{k: r.get(k) for k in COLONNES_COMPACTES if k in r} for r in lignes],
        "sql": requete,
        "source": config.SOURCE_MIXTE if filtres.get("statut") != "prospect_froid" else db.source_sirene(),
        "moteur_distance": "haversine (vol d'oiseau × coef_detour, temps estimé)",
    }
    total_nn = int(lignes[0].get("total_effectif_non_renseigne") or 0) if lignes else 0
    if filtres.get("effectif_min") is not None or filtres.get("effectif_max") is not None:
        # Filtre d'effectif : les comptes sans tranche connue sont GARDÉS et comptés à part, pour être signalés
        # (« effectif non renseigné, à vérifier »), jamais écartés en silence ni estimés.
        out["repartition_effectif"] = {
            "dans_la_tranche_demandee": total - total_nn,
            "effectif_non_renseigne_a_verifier": total_nn,
        }
    if nn:
        out["effectif_non_renseigne"] = nn
    if avert:
        out["avertissement"] = avert
    homonymes = _homonymes(lignes)
    if homonymes:
        out["homonymes"] = homonymes
    return out


def _homonymes(lignes: list[dict]) -> list[dict]:
    vus: dict[str, list[dict]] = {}
    for r in lignes:
        cle = re.sub(r"\W+", " ", (r.get("raison_sociale") or "").lower()).strip()
        vus.setdefault(cle, []).append(r)
    return [
        {
            "raison_sociale": g[0]["raison_sociale"],
            "communes": [x.get("commune") for x in g],
            "sirens": [x.get("siren") for x in g],
        }
        for g in vus.values()
        if len(g) > 1
    ]


# ----------------------------------------------------------------------------- get_fiche_entreprise
def get_fiche_entreprise(id_ca: str, siren: str | None = None, id_compte: str | None = None) -> dict:
    if not siren and not id_compte:
        return {"error": "Indiquer un siren (9 chiffres) ou un id_compte."}
    if siren and not re.fullmatch(r"\d{9}", siren.replace(" ", "")):
        return {"error": "SIREN invalide : 9 chiffres attendus."}
    siren = siren.replace(" ", "") if siren else None
    try:
        cle, val = ("siren", siren) if siren else ("id_compte", id_compte)
        comptes = db.lire(f"SELECT * FROM agent.comptes WHERE {cle} = %s", (val,), id_ca=id_ca)
        if not comptes:
            if siren:
                froid = db.lire(
                    "SELECT * FROM agent.univers_prospection WHERE siren = %s ORDER BY est_siege DESC",
                    (siren,),
                    id_ca=id_ca,
                )
                if froid:
                    return {
                        "type": "prospect_froid",
                        "etablissements": froid[:5],
                        "count": len(froid),
                        "note": "Entreprise absente du CRM : information publique Sirene uniquement.",
                        "source": db.source_sirene(),
                    }
            # Cloisonnement : on ne dit pas si le compte existe chez un autre CA.
            return {"error": "Aucun compte accessible pour cet identifiant dans votre portefeuille.", "count": 0}
        c = comptes[0]
        idc = c["id_compte"]
        contrats = db.lire(
            "SELECT famille, offre, college, date_effet, date_echeance, date_resiliation, actif, "
            "jours_avant_echeance, nb_beneficiaires, cotisation_annuelle_eur, ratio_sp "
            "FROM agent.contrats WHERE id_compte = %s ORDER BY actif DESC, date_echeance",
            (idc,),
            id_ca=id_ca,
        )
        interactions = db.lire(
            "SELECT date, canal, objet, doc_id, jours_ecoules FROM agent.interactions "
            "WHERE id_compte = %s ORDER BY date DESC LIMIT 5",
            (idc,),
            id_ca=id_ca,
        )
        alertes = db.lire(
            "SELECT type, date, detail FROM agent.alertes WHERE id_compte = %s AND NOT cloturee ORDER BY date DESC",
            (idc,),
            id_ca=id_ca,
        )
        horaires = db.lire(
            "SELECT jour_semaine, debut, fin FROM agent.horaires_visite WHERE id_compte = %s "
            "ORDER BY jour_semaine, debut",
            (idc,),
            id_ca=id_ca,
        )
        opportunites = db.lire(
            "SELECT famille, etape, montant_estime_eur, date_cible FROM agent.opportunites WHERE id_compte = %s",
            (idc,),
            id_ca=id_ca,
        )
        interlocuteurs = db.lire(
            "SELECT fonction, decideur FROM agent.interlocuteurs WHERE id_compte = %s", (idc,), id_ca=id_ca
        )
    except Exception as e:  # noqa: BLE001
        return {"error": f"Fiche indisponible : {str(e).splitlines()[0][:200]}"}
    # Un contrat résilié (actif = false) n'est pas détenu, même si le compte reste « client ».
    detenues = sorted({ct["famille"] for ct in contrats if ct.get("actif")})
    return {
        "type": "compte",
        "identite": {
            k: c.get(k)
            for k in (
                "siren",
                "siret",
                "raison_sociale",
                "enseigne",
                "est_siege",
                "code_naf",
                "libelle_naf",
                "secteur_regroupe",
                "libelle_tranche_entreprise",
                "segment",
                "categorie_entreprise",
                "adresse",
                "code_postal",
                "commune",
                "geo_source",
            )
        },
        "relation_simulee": {
            k: c.get(k)
            for k in (
                "id_compte",
                "statut",
                "non_attribue",
                "potentiel_annuel_eur",
                "date_dernier_contact",
                "jours_depuis_contact",
                "priorite_manuelle",
                "prochaine_echeance",
                "jours_avant_echeance",
                "ratio_sp_max",
            )
        },
        "familles_detenues": detenues,
        "familles_absentes": sorted(set(FAMILLES) - set(detenues)),
        "contrats": contrats,
        "interactions": interactions,
        "alertes": alertes,
        "horaires_visite": horaires,
        "opportunites": opportunites,
        "interlocuteurs": interlocuteurs,
        "effectif": (c.get("libelle_tranche_entreprise") or "effectif non renseigné") + " (tranche Insee)",
        "source": f"{db.source_sirene()} pour l'identité ; relation commerciale simulée",
        "count": 1,
    }
