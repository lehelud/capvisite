"""Charge les référentiels réels volumineux dans ref.* :
- communes de la zone (API Géo, geo.api.gouv.fr) : code Insee, nom, codes postaux, centroïde ;
- sous-classes NAF rév. 2 depuis le fichier Insee (naf2008_liste_n5.xls ou un CSV code;libelle).

Usage :
    python scripts/load_ref.py --departements 29,56 --naf data/ref/naf2008_liste_n5.xls
"""

from __future__ import annotations

import argparse
import os
import re

import httpx
import polars as pl
import psycopg

GEO_API = "https://geo.api.gouv.fr/departements/{dep}/communes"

# Correspondance division NAF rév. 2 -> section (nomenclature officielle)
SECTIONS_NAFREV2 = [
    ("A", 1, 3), ("B", 5, 9), ("C", 10, 33), ("D", 35, 35), ("E", 36, 39), ("F", 41, 43),
    ("G", 45, 47), ("H", 49, 53), ("I", 55, 56), ("J", 58, 63), ("K", 64, 66), ("L", 68, 68),
    ("M", 69, 75), ("N", 77, 82), ("O", 84, 84), ("P", 85, 85), ("Q", 86, 88), ("R", 90, 93),
    ("S", 94, 96), ("T", 97, 98), ("U", 99, 99),
]


def section_nafrev2(code: str) -> str | None:
    m = re.match(r"^(\d{2})", code or "")
    if not m:
        return None
    div = int(m.group(1))
    return next((s for s, lo, hi in SECTIONS_NAFREV2 if lo <= div <= hi), None)


def charger_communes(cur: psycopg.Cursor, departements: list[str]) -> int:
    n = 0
    with httpx.Client(timeout=30) as cli:
        for dep in departements:
            r = cli.get(GEO_API.format(dep=dep), params={"fields": "code,nom,codesPostaux,centre", "format": "json"})
            r.raise_for_status()
            for c in r.json():
                lon, lat = (c.get("centre") or {}).get("coordinates", [None, None])
                cur.execute(
                    """INSERT INTO ref.communes (code_insee, nom, departement, codes_postaux, lat, lon)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (code_insee) DO UPDATE SET nom = EXCLUDED.nom, codes_postaux = EXCLUDED.codes_postaux,
                                                              lat = EXCLUDED.lat, lon = EXCLUDED.lon""",
                    (c["code"], c["nom"], dep, c.get("codesPostaux"), lat, lon),
                )
                n += 1
    return n


def lire_naf(chemin: str) -> pl.DataFrame:
    """Accepte le fichier Insee (xls/xlsx) ou un CSV ; repère les colonnes code et libellé."""
    if chemin.lower().endswith((".xls", ".xlsx")):
        brut = pl.read_excel(chemin, has_header=False, infer_schema_length=0)
    else:
        brut = pl.read_csv(chemin, has_header=False, infer_schema_length=0, separator=";")
    motif = r"^\d{2}\.\d{2}[A-Z]$"
    col_code = next(c for c in brut.columns if brut[c].cast(pl.Utf8).str.contains(motif).sum() > 100)
    idx = brut.columns.index(col_code)
    col_lib = brut.columns[idx + 1]
    return (
        brut.select(pl.col(col_code).cast(pl.Utf8).str.strip_chars().alias("code"),
                    pl.col(col_lib).cast(pl.Utf8).str.strip_chars().alias("libelle"))
        .filter(pl.col("code").str.contains(motif))
        .unique("code")
    )


def charger_naf(cur: psycopg.Cursor, chemin: str) -> int:
    naf = lire_naf(chemin)
    for code, libelle in naf.iter_rows():
        cur.execute(
            """INSERT INTO ref.naf (nomenclature, code, libelle, section, division)
               VALUES ('NAFRev2', %s, %s, %s, %s)
               ON CONFLICT (nomenclature, code) DO UPDATE SET libelle = EXCLUDED.libelle""",
            (code, libelle, section_nafrev2(code), code[:2]),
        )
    return naf.height


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--departements", default="29,56")
    ap.add_argument("--naf", help="fichier Insee des sous-classes NAF rév. 2 (xls) ou CSV code;libelle")
    ap.add_argument("--dsn", default=os.getenv("DATABASE_URL"))
    a = ap.parse_args()
    deps = [d.strip() for d in a.departements.split(",") if d.strip()]
    with psycopg.connect(a.dsn) as cnx, cnx.cursor() as cur:
        print(f"communes : {charger_communes(cur, deps)}")
        if a.naf:
            print(f"NAF rév. 2 : {charger_naf(cur, a.naf)} sous-classes")
        cur.execute("UPDATE ref.meta SET valeur = %s WHERE cle = 'zone'", (",".join(deps),))


if __name__ == "__main__":
    main()
