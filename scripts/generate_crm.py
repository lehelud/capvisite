"""Génère le CRM FICTIF de la « Mutuelle Exemplia », rattaché à de VRAIES entreprises Sirene déjà chargées.

Tout ce qui est écrit ici est simulé : statut client/prospect, potentiel, contrats, interlocuteurs (fonction
seulement, jamais de nom), horaires de visite, interactions, opportunités, RDV, alertes (neutres), indisponibilités.
Les entreprises (SIREN, dénomination, adresse, NAF, tranche, coordonnées) restent celles de l'Insee.

Déterministe à graine égale (CLAUDE.md § 3.4). Les seuils d'alerte viennent de ref.regles_metier ;
« aujourd'hui » = ref.meta.date_reference.

Usage :
    python scripts/generate_crm.py --seed 42 --n 1200
    python scripts/generate_crm.py --seed 42 --n 1200 --remplacer        # efface le CRM simulé existant
    python scripts/generate_crm.py --seed 7 --dsn "$DATABASE_URL_VARIANTE"  # base variante (anti-codage en dur)

Base variante : les vues agent.* lisent le schéma crm en dur ; la variante se fait donc dans une AUTRE base
(--dsn), avec les mêmes fichiers db/, plutôt que dans un schéma crm_variante.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

# ----------------------------------------------------------------------------- paramètres de simulation
# Paramètres de la SIMULATION (pas des règles métier de l'application) : CLAUDE.md § 3.4.
PART_STATUT = {"client": 0.35, "prospect": 0.55, "ancien_client": 0.10}
PART_PROSPECTS_NON_ATTRIBUES = 0.20
PART_CLIENTS_SANTE = 0.85
PART_SANTE_SANS_PREVOYANCE = 0.45
PART_EPARGNE_RETRAITE = 0.10
PART_PIEGE_RESILIE = 0.03  # contrat santé résilié, compte resté « client »
PART_PIEGE_FERME_MERCREDI = 0.05
PART_PIEGE_APRES_MIDI = 0.05
PART_PRIORITE_MANUELLE = 0.05
POIDS_SEGMENT = {"TPE": 1.0, "PME": 3.0, "ETI": 2.0, "GE": 1.0, None: 0.6}  # une mutuelle vise d'abord les PME
RDV_PAR_CA = 4
HORIZON_RDV_J = 14

FONCTIONS = [
    "Dirigeant",
    "DRH",
    "DAF",
    "Responsable paie",
    "Responsable administratif",
    "Gérant",
    "Directeur général",
    "Assistante de direction",
    "Représentant du CSE",
]
OFFRES = {
    "sante_collective": ["Exemplia Santé Essentiel", "Exemplia Santé Confort", "Exemplia Santé Intégral"],
    "prevoyance_collective": ["Exemplia Prévoyance Socle", "Exemplia Prévoyance Cadres", "Exemplia Prévoyance Plus"],
    "epargne_salariale": ["Exemplia Épargne PEE", "Exemplia Épargne PERCOL"],
    "retraite_collective": ["Exemplia Retraite PERO", "Exemplia Retraite Article 83"],
}
OBJETS = {
    "visite": [
        "Point annuel sur le contrat",
        "Présentation de l'offre prévoyance",
        "Découverte de l'entreprise",
        "Revue des garanties santé",
        "Présentation de l'épargne salariale",
    ],
    "telephone": ["Prise de rendez-vous", "Question sur les garanties", "Suivi de la proposition", "Relance devis"],
    "email": ["Envoi de documentation", "Envoi de proposition", "Confirmation de rendez-vous"],
    "visio": ["Point de suivi", "Présentation de l'offre"],
    "salon": ["Rencontre sur un salon professionnel"],
}
CANAUX = ["visite", "telephone", "email", "visio", "salon"]
POIDS_CANAUX = [0.35, 0.30, 0.25, 0.07, 0.03]

# Horaires de visite plausibles par secteur (jour ISO 1 = lundi). Fictifs.
_SEMAINE = [1, 2, 3, 4, 5]
HORAIRES_SECTEUR = {
    "BTP": ({d: [("07:30", "12:00"), ("13:30", "16:30")] for d in _SEMAINE}),
    "Industrie": ({d: [("08:00", "12:00"), ("13:30", "17:00")] for d in _SEMAINE}),
    "Commerce": ({1: [("14:00", "18:00")], **{d: [("09:30", "12:00"), ("14:00", "18:00")] for d in [2, 3, 4, 5, 6]}}),
    "Hôtellerie-restauration": ({d: [("10:00", "11:30"), ("14:30", "17:00")] for d in [2, 3, 4, 5, 6]}),
    "Agriculture": ({d: [("08:00", "12:00"), ("14:00", "17:00")] for d in _SEMAINE}),
    "Transport et logistique": ({d: [("08:00", "12:00"), ("13:30", "17:30")] for d in _SEMAINE}),
}
HORAIRES_DEFAUT = {d: [("09:00", "12:00"), ("14:00", "17:30")] for d in _SEMAINE}

ORDRE_TRANCHES = ["NN", "00", "01", "02", "03", "11", "12", "21", "22", "31", "32", "41", "42", "51", "52", "53"]


# ----------------------------------------------------------------------------- structures
@dataclass
class Tranche:
    code: str
    effectif_min: int | None
    effectif_max: int | None
    effectif_estime: int | None
    segment: str | None


@dataclass
class Resultat:
    tables: dict[str, list[dict]] = field(default_factory=lambda: defaultdict(list))
    manifeste: dict = field(default_factory=dict)


# ----------------------------------------------------------------------------- utilitaires
def _hm(s: str) -> dt.time:
    h, m = s.split(":")
    return dt.time(int(h), int(m))


def _cle_nom(nom: str | None) -> str:
    return re.sub(r"\W+", " ", (nom or "").lower()).strip()


def _jours_ouvres(debut: dt.date, nb: int, feries: set[dt.date]) -> list[dt.date]:
    out, d = [], debut
    while len(out) < nb:
        d += dt.timedelta(days=1)
        if d.isoweekday() <= 5 and d not in feries:
            out.append(d)
    return out


def choisir_etablissement(etabs: list[dict], deps: set[str]) -> dict:
    """Siège s'il est dans la zone, sinon le plus gros établissement de la zone (CLAUDE.md § 3.4)."""
    dans_zone = [e for e in etabs if e["departement"] in deps]
    sieges = [e for e in dans_zone if e.get("est_siege")]
    if sieges:
        return sieges[0]
    rang = {c: i for i, c in enumerate(ORDRE_TRANCHES)}
    return max(sorted(dans_zone, key=lambda e: e["siret"]), key=lambda e: rang.get(e.get("tranche_etab") or "NN", 0))


def tirage_pondere(rng: random.Random, items: list[dict], poids: list[float], n: int) -> list[dict]:
    """Tirage sans remise pondéré (Efraimidis-Spirakis), déterministe à graine égale."""
    cles = [(rng.random() ** (1.0 / w) if w > 0 else 0.0, i) for i, w in enumerate(poids)]
    cles.sort(reverse=True)
    return [items[i] for _, i in cles[:n]]


# ----------------------------------------------------------------------------- génération
def generer(
    etablissements: list[dict],
    cas: list[dict],
    tranches: dict[str, Tranche],
    date_ref: dt.date,
    regles: dict[str, float],
    feries: set[dt.date],
    seed: int,
    n: int,
) -> Resultat:
    """Fonction pure : entrées Sirene + paramètres -> lignes des tables crm.* et manifeste des pièges."""
    rng = random.Random(seed)
    res = Resultat()
    deps = {d for ca in cas for d in ca["departements"]}

    # 1. Un compte par SIREN, établissement visité choisi, tirage stratifié par taille (poids par segment).
    par_siren: dict[str, list[dict]] = defaultdict(list)
    for e in sorted(etablissements, key=lambda x: x["siret"]):
        if e["departement"] in deps and e.get("lat") is not None:
            par_siren[e["siren"]].append(e)
    candidats = [
        choisir_etablissement(v, deps) | {"tranche_ul": v[0].get("tranche_ul")} for _, v in sorted(par_siren.items())
    ]
    poids = [
        POIDS_SEGMENT.get(
            tranches.get(c.get("tranche_ul") or "NN", Tranche("NN", None, None, None, None)).segment,
            POIDS_SEGMENT[None],
        )
        for c in candidats
    ]
    retenus = tirage_pondere(rng, candidats, poids, min(n, len(candidats)))
    retenus.sort(key=lambda e: e["siren"])

    cas_par_dep: dict[str, list[str]] = defaultdict(list)
    for ca in sorted(cas, key=lambda c: c["id_ca"]):
        for d in ca["departements"]:
            cas_par_dep[d].append(ca["id_ca"])

    statuts = list(PART_STATUT)
    seuil_ech = regles["seuil_echeance_j"]
    seuil_sp = regles["seuil_ratio_sp"]
    pieges = defaultdict(list)
    T = res.tables
    k_ct = k_it = k_int = k_op = k_al = 0

    for i, e in enumerate(retenus, start=1):
        idc = f"C{i:05d}"
        tr = tranches.get(e.get("tranche_ul") or "NN") or Tranche("NN", None, None, None, None)
        statut = rng.choices(statuts, weights=[PART_STATUT[s] for s in statuts])[0]
        id_ca = rng.choice(cas_par_dep[e["departement"]])
        if statut == "prospect" and rng.random() < PART_PROSPECTS_NON_ATTRIBUES:
            id_ca = None
        potentiel = round(tr.effectif_estime * rng.uniform(250, 900), -2) if tr.effectif_estime else None
        if statut == "client":
            dernier = date_ref - dt.timedelta(days=rng.randint(5, 420))
        elif statut == "prospect":
            dernier = None if rng.random() < 0.3 else date_ref - dt.timedelta(days=rng.randint(10, 700))
        else:
            dernier = date_ref - dt.timedelta(days=rng.randint(200, 1500))
        T["comptes"].append(
            {
                "id_compte": idc,
                "siren": e["siren"],
                "siret_visite": e["siret"],
                "id_ca": id_ca,
                "statut": statut,
                "potentiel_annuel_eur": potentiel,
                "date_entree_crm": date_ref - dt.timedelta(days=rng.randint(30, 3000)),
                "date_dernier_contact": dernier,
                "priorite_manuelle": rng.randint(1, 3) if rng.random() < PART_PRIORITE_MANUELLE else None,
            }
        )
        if tr.code == "NN":
            pieges["effectif_non_renseigne"].append(idc)
        if e.get("geo_source") == "centroide_commune":
            pieges["geoloc_centroide"].append(idc)
        if not e.get("est_siege"):
            pieges["siege_hors_zone_ou_secondaire"].append(idc)

        # Interlocuteurs : fonction seulement (entreprises réelles : aucun nom).
        for j, fonction in enumerate(rng.sample(FONCTIONS, rng.randint(1, 3))):
            k_int += 1
            T["interlocuteurs"].append(
                {"id_interlocuteur": f"I{k_int:06d}", "id_compte": idc, "fonction": fonction, "decideur": j == 0}
            )

        # Contrats (clients et anciens clients).
        def contrat(famille: str, resilie_le: dt.date | None = None, tr: Tranche = tr, idc: str = idc) -> dict:
            nonlocal k_ct
            k_ct += 1
            effet = date_ref - dt.timedelta(days=rng.randint(90, 2500))
            # Échéance : au 31/12 (cas le plus fréquent) ou à la date anniversaire, la prochaine après date_ref.
            mois, jour_m = (12, 31) if rng.random() < 0.6 else (effet.month, min(effet.day, 28))
            echeance = next(
                d
                for d in (dt.date(date_ref.year, mois, jour_m), dt.date(date_ref.year + 1, mois, jour_m))
                if d >= date_ref
            )
            plafond = tr.effectif_max if tr.effectif_max is not None else (tr.effectif_min or 5)
            plancher = max(1, min(tr.effectif_min or 1, plafond))
            nb = rng.randint(plancher, max(plancher, plafond)) if plafond else 1  # jamais > effectif_max
            prime = {
                "sante_collective": (450, 1200),
                "prevoyance_collective": (120, 450),
                "epargne_salariale": (200, 900),
                "retraite_collective": (300, 1500),
            }[famille]
            return {
                "id_contrat": f"K{k_ct:06d}",
                "id_compte": idc,
                "famille": famille,
                "offre": rng.choice(OFFRES[famille]),
                "college": rng.choice(["ensemble", "ensemble", "cadres", "non_cadres"]),
                "date_effet": effet,
                "date_echeance": echeance,
                "date_resiliation": resilie_le if resilie_le is None or resilie_le >= effet else effet,
                "nb_beneficiaires": nb,
                "cotisation_annuelle_eur": round(nb * rng.uniform(*prime), 2),
                "ratio_sp": round(min(1.6, max(0.2, rng.gauss(0.78, 0.2))), 3),
            }

        contrats: list[dict] = []
        if statut == "client":
            if rng.random() < PART_CLIENTS_SANTE:
                resil = (
                    date_ref - dt.timedelta(days=rng.randint(10, 200)) if rng.random() < PART_PIEGE_RESILIE else None
                )
                contrats.append(contrat("sante_collective", resil))
                if resil:
                    pieges["contrat_resilie_compte_client"].append(idc)
                if rng.random() >= PART_SANTE_SANS_PREVOYANCE:
                    contrats.append(contrat("prevoyance_collective"))
            else:
                contrats.append(contrat(rng.choice(["prevoyance_collective", "epargne_salariale"])))
            if rng.random() < PART_EPARGNE_RETRAITE:
                contrats.append(contrat(rng.choice(["epargne_salariale", "retraite_collective"])))
        elif statut == "ancien_client":
            contrats.append(contrat("sante_collective", date_ref - dt.timedelta(days=rng.randint(60, 1200))))
        T["contrats"].extend(contrats)

        # Alertes NEUTRES (jamais de fait négatif inventé sur une entreprise réelle).
        for ct in contrats:
            actif = ct["date_resiliation"] is None or ct["date_resiliation"] > date_ref
            if actif and 0 <= (ct["date_echeance"] - date_ref).days <= seuil_ech:
                k_al += 1
                T["alertes"].append(
                    {
                        "id_alerte": f"A{k_al:06d}",
                        "id_compte": idc,
                        "type": "echeance_proche",
                        "date": date_ref - dt.timedelta(days=rng.randint(0, 20)),
                        "detail": f"Échéance {ct['famille'].replace('_', ' ')} le {ct['date_echeance']:%d/%m/%Y}",
                        "cloturee": False,
                    }
                )
            if actif and ct["ratio_sp"] > seuil_sp:
                k_al += 1
                T["alertes"].append(
                    {
                        "id_alerte": f"A{k_al:06d}",
                        "id_compte": idc,
                        "type": "sp_eleve",
                        "date": date_ref - dt.timedelta(days=rng.randint(0, 60)),
                        "detail": f"Rapport S/P {ct['ratio_sp']:.0%} (simulé)",
                        "cloturee": False,
                    }
                )
        for type_, part, detail in (
            ("demande_devis", 0.03, "Demande de devis reçue (simulée)"),
            ("evolution_effectif", 0.02, "Évolution d'effectif à vérifier"),
            ("changement_interlocuteur", 0.02, "Nouvel interlocuteur à rencontrer"),
        ):
            if statut != "ancien_client" and rng.random() < part:
                k_al += 1
                T["alertes"].append(
                    {
                        "id_alerte": f"A{k_al:06d}",
                        "id_compte": idc,
                        "type": type_,
                        "date": date_ref - dt.timedelta(days=rng.randint(0, 45)),
                        "detail": detail,
                        "cloturee": False,
                    }
                )

        # Horaires de visite (fictifs) + pièges de fenêtres.
        horaires = {d: list(c) for d, c in HORAIRES_SECTEUR.get(e.get("secteur_regroupe"), HORAIRES_DEFAUT).items()}
        u = rng.random()
        if u < PART_PIEGE_FERME_MERCREDI and 3 in horaires:
            del horaires[3]
            pieges["ferme_mercredi"].append(idc)
        elif u < PART_PIEGE_FERME_MERCREDI + PART_PIEGE_APRES_MIDI:
            horaires = {
                d: [c for c in cr if _hm(c[0]) >= dt.time(12, 0)] or [("14:00", "17:30")] for d, cr in horaires.items()
            }
            pieges["apres_midi_seulement"].append(idc)
        for jour, creneaux in sorted(horaires.items()):
            for debut, fin in creneaux:
                T["horaires_visite"].append(
                    {"id_compte": idc, "jour_semaine": jour, "debut": _hm(debut), "fin": _hm(fin)}
                )

        # Interactions passées.
        nb_inter = {"client": rng.randint(1, 8), "prospect": rng.randint(0, 3), "ancien_client": rng.randint(1, 4)}[
            statut
        ]
        if dernier is None:
            nb_inter = 0
        for j in range(nb_inter):
            k_it += 1
            canal = rng.choices(CANAUX, weights=POIDS_CANAUX)[0]
            jour = dernier if j == 0 else dernier - dt.timedelta(days=rng.randint(20, 900))
            T["interactions"].append(
                {
                    "id_interaction": f"H{k_it:06d}",
                    "id_compte": idc,
                    "id_ca": id_ca,
                    "date": jour,
                    "canal": canal,
                    "objet": rng.choice(OBJETS[canal]),
                    "doc_id": None,
                }
            )  # comptes rendus : scripts/generate_rag.py

        # Opportunités sur les familles non détenues.
        detenues = {c["famille"] for c in contrats if c["date_resiliation"] is None}
        absentes = [f for f in OFFRES if f not in detenues]
        if statut != "ancien_client" and absentes and rng.random() < 0.2:
            k_op += 1
            T["opportunites"].append(
                {
                    "id_opportunite": f"O{k_op:06d}",
                    "id_compte": idc,
                    "famille": rng.choice(absentes),
                    "etape": rng.choice(["detection", "qualification", "proposition", "negociation"]),
                    "montant_estime_eur": round(potentiel * rng.uniform(0.1, 0.4), -2) if potentiel else None,
                    "date_cible": date_ref + dt.timedelta(days=rng.randint(15, 240)),
                }
            )

    # 2. RDV déjà calés (contraintes dures) : dans un créneau d'ouverture, jours ouvrés non fériés.
    horaires_par_compte: dict[str, dict[int, list[tuple[dt.time, dt.time]]]] = defaultdict(lambda: defaultdict(list))
    for h in T["horaires_visite"]:
        horaires_par_compte[h["id_compte"]][h["jour_semaine"]].append((h["debut"], h["fin"]))
    jours = _jours_ouvres(date_ref, HORIZON_RDV_J, feries)

    # Indisponibilités du CA : une demi-journée (réunion d'agence) dans la semaine suivant la date de référence.
    indispo_jour: dict[str, dt.date] = {}
    for i, ca in enumerate(sorted(cas, key=lambda c: c["id_ca"]), start=1):
        jour = rng.choice(jours[:5])
        indispo_jour[ca["id_ca"]] = jour
        T["indisponibilites_ca"].append(
            {
                "id_indispo": f"D{i:04d}",
                "id_ca": ca["id_ca"],
                "debut": dt.datetime.combine(jour, dt.time(13, 30)),
                "fin": dt.datetime.combine(jour, dt.time(18, 0)),
                "motif": "Réunion d'agence (simulée)",
            }
        )

    k_rdv = 0
    for ca in sorted(cas, key=lambda c: c["id_ca"]):
        comptes_ca = [c for c in T["comptes"] if c["id_ca"] == ca["id_ca"] and c["statut"] != "ancien_client"]
        jours_pris: set[dt.date] = {indispo_jour[ca["id_ca"]]}  # aucun RDV le jour de la réunion d'agence
        for c in rng.sample(comptes_ca, min(RDV_PAR_CA, len(comptes_ca))):
            for jour in rng.sample(jours, len(jours)):
                creneaux = [
                    cr
                    for cr in horaires_par_compte[c["id_compte"]].get(jour.isoweekday(), [])
                    if (dt.datetime.combine(jour, cr[1]) - dt.datetime.combine(jour, cr[0])).seconds >= 5400
                ]
                if jour in jours_pris or not creneaux:
                    continue
                debut = dt.datetime.combine(jour, creneaux[0][0]) + dt.timedelta(minutes=30)
                k_rdv += 1
                T["rdv"].append(
                    {
                        "id_rdv": f"R{k_rdv:05d}",
                        "id_compte": c["id_compte"],
                        "id_ca": ca["id_ca"],
                        "debut": debut,
                        "fin": debut + dt.timedelta(minutes=45),
                        "statut": "confirme",
                    }
                )
                jours_pris.add(jour)
                break

    # 3. Homonymes RÉELS présents dans l'échantillon (même dénomination, SIREN différents).
    noms: dict[str, list[str]] = defaultdict(list)
    for e, c in zip(retenus, T["comptes"], strict=True):
        noms[_cle_nom(e.get("raison_sociale"))].append(c["id_compte"])
    pieges["homonymes"] = [v for k, v in sorted(noms.items()) if k and len(v) > 1]

    res.manifeste = {
        "avertissement": "Pour les humains uniquement : le code de l'agent ne lit jamais ce fichier.",
        "graine": seed,
        "date_reference": date_ref.isoformat(),
        "comptes": len(T["comptes"]),
        "pieges": {k: {"nombre": len(v), "exemples": v[:10]} for k, v in sorted(pieges.items())},
        "repartition_statut": {s: sum(c["statut"] == s for c in T["comptes"]) for s in PART_STATUT},
    }
    return res


# ----------------------------------------------------------------------------- base de données
ORDRE_TABLES = [
    "comptes",
    "interlocuteurs",
    "contrats",
    "horaires_visite",
    "interactions",
    "opportunites",
    "rdv",
    "alertes",
    "indisponibilites_ca",
]

SQL_ETABLISSEMENTS = """
SELECT e.siret, e.siren, e.est_siege, e.departement, e.tranche_effectifs AS tranche_etab, e.lat, e.lon, e.geo_source,
       coalesce(ul.denomination, ul.denomination_usuelle, e.enseigne, e.denomination_usuelle) AS raison_sociale,
       ul.tranche_effectifs AS tranche_ul, sec.secteur_regroupe
FROM sirene.etablissements e
JOIN sirene.unites_legales ul USING (siren)
LEFT JOIN ref.naf naf ON naf.code = e.activite_principale AND naf.nomenclature = coalesce(e.nomenclature_activite, 'NAFRev2')
LEFT JOIN ref.naf_sections sec ON sec.nomenclature = naf.nomenclature AND sec.section = naf.section
WHERE e.etat_administratif = 'A' AND e.departement = ANY(%s)"""


def lire_entrees(cur) -> tuple[list[dict], list[dict], dict[str, Tranche], dt.date, dict[str, float], set[dt.date]]:
    cur.execute("SELECT id_ca, departements FROM crm.charges_affaires")
    cas = [{"id_ca": r[0], "departements": list(r[1])} for r in cur.fetchall()]
    deps = sorted({d for ca in cas for d in ca["departements"]})
    cur.execute(SQL_ETABLISSEMENTS, (deps,))
    cols = [d.name for d in cur.description]
    etabs = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    cur.execute("SELECT code, effectif_min, effectif_max, effectif_estime, segment FROM ref.tranches_effectifs")
    tranches = {r[0]: Tranche(*r) for r in cur.fetchall()}
    cur.execute("SELECT valeur FROM ref.meta WHERE cle = 'date_reference'")
    date_ref = dt.date.fromisoformat(cur.fetchone()[0])
    cur.execute("SELECT cle, valeur FROM ref.regles_metier")
    regles = {k: float(v) for k, v in cur.fetchall()}
    cur.execute("SELECT jour FROM ref.jours_feries")
    feries = {r[0] for r in cur.fetchall()}
    return etabs, cas, tranches, date_ref, regles, feries


def ecrire(cur, res: Resultat, remplacer: bool) -> None:
    cur.execute("SELECT count(*) FROM crm.comptes")
    if cur.fetchone()[0] and not remplacer:
        raise SystemExit("crm.comptes n'est pas vide : relancer avec --remplacer pour régénérer le CRM simulé.")
    if remplacer:
        # Les tournées sauvegardées et les documents RAG référencent les comptes : on les efface aussi.
        cur.execute("DELETE FROM app.tournees")
        cur.execute("DELETE FROM rag.documents WHERE id_compte IS NOT NULL")
        for t in reversed(ORDRE_TABLES):
            cur.execute(f"DELETE FROM crm.{t}")
    for t in ORDRE_TABLES:
        lignes = res.tables.get(t, [])
        if not lignes:
            continue
        cols = list(lignes[0])
        with cur.copy(f"COPY crm.{t} ({', '.join(cols)}) FROM STDIN") as cp:
            for ligne in lignes:
                cp.write_row([ligne[c] for c in cols])
        print(f"crm.{t} : {len(lignes)} lignes")
    cur.execute("UPDATE ref.meta SET valeur = %s WHERE cle = 'graine_crm'", (str(res.manifeste["graine"]),))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--n", type=int, default=1200)
    ap.add_argument("--dsn", default=os.getenv("DATABASE_URL"))
    ap.add_argument("--remplacer", action="store_true", help="efface le CRM simulé existant avant d'écrire")
    ap.add_argument("--manifeste", default="data/_manifest_pieges.json")
    a = ap.parse_args()

    import psycopg

    with psycopg.connect(a.dsn) as cnx, cnx.cursor() as cur:
        etabs, cas, tranches, date_ref, regles, feries = lire_entrees(cur)
        print(f"{len(etabs)} établissements Sirene dans la zone, {len(cas)} chargés d'affaires, référence {date_ref}")
        res = generer(etabs, cas, tranches, date_ref, regles, feries, a.seed, a.n)
        ecrire(cur, res, a.remplacer)
    Path(a.manifeste).parent.mkdir(parents=True, exist_ok=True)
    Path(a.manifeste).write_text(json.dumps(res.manifeste, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"manifeste des pièges : {a.manifeste}")
    print(json.dumps(res.manifeste["repartition_statut"], ensure_ascii=False))


if __name__ == "__main__":
    main()
