"""Charge les VRAIES données Sirene (Insee, Licence Ouverte Etalab 2.0) de la zone dans sirene.*.

Sources (data.gouv.fr, alimentées par l'Insee) :
- « Base Sirene des entreprises et de leurs établissements » : StockUniteLegale, StockEtablissement ;
- « Géolocalisation des établissements du répertoire SIRENE - pour les études statistiques ».

Filtres appliqués (voir CLAUDE.md § 3.2) :
- établissements de la zone (code commune), actifs (etatAdministratif = A) ;
- statut de diffusion « O » pour l'établissement ET l'unité légale (on écarte les diffusions partielles « P ») ;
- employeurs (caractereEmployeur = O), sauf --inclure-non-employeurs ;
- hors entrepreneurs individuels (catégorie juridique 1000 = personne physique), sauf --inclure-ei.

Géolocalisation, par ordre de préférence : fichier de géolocalisation Insee -> coordonnées Lambert du stock
-> centroïde de la commune (signalé dans geo_source).

Usage :
    python scripts/load_sirene.py --departements 29,56                      # télécharge (~ plusieurs Go) puis charge
    python scripts/load_sirene.py --etab StockEtablissement_utf8.csv --ul StockUniteLegale_utf8.csv --geo geoloc.csv
    python scripts/load_sirene.py ... --parquet-seulement                  # écrit data/sirene/*.parquet sans toucher la base
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import os
import zipfile
from pathlib import Path

import httpx
import polars as pl
from pyproj import Transformer

DATASET_STOCK = "5b7ffc618b4c4169d30727e0"   # Base Sirene des entreprises et de leurs établissements
DATASET_GEO = "61d5e2d372a52d9f9411ff88"     # Géolocalisation des établissements Sirene (études statistiques)
API_DATAGOUV = "https://www.data.gouv.fr/api/1/datasets/{id}/"

COLS_ETAB = {
    "siret": "siret", "siren": "siren", "nic": "nic",
    "etablissementSiege": "est_siege",
    "enseigne1Etablissement": "enseigne",
    "denominationUsuelleEtablissement": "denomination_usuelle",
    "activitePrincipaleEtablissement": "activite_principale",
    "nomenclatureActivitePrincipaleEtablissement": "nomenclature_activite",
    "activitePrincipaleNAF25Etablissement": "activite_principale_naf25",
    "trancheEffectifsEtablissement": "tranche_effectifs",
    "anneeEffectifsEtablissement": "annee_effectifs",
    "caractereEmployeurEtablissement": "caractere_employeur",
    "dateCreationEtablissement": "date_creation",
    "etatAdministratifEtablissement": "etat_administratif",
    "statutDiffusionEtablissement": "statut_diffusion",
    "numeroVoieEtablissement": "numero_voie",
    "indiceRepetitionEtablissement": "indice_repetition",
    "typeVoieEtablissement": "type_voie",
    "libelleVoieEtablissement": "libelle_voie",
    "complementAdresseEtablissement": "complement_adresse",
    "codePostalEtablissement": "code_postal",
    "codeCommuneEtablissement": "code_commune",
    "libelleCommuneEtablissement": "libelle_commune",
    "coordonneeLambertAbscisseEtablissement": "x_stock",
    "coordonneeLambertOrdonneeEtablissement": "y_stock",
}
COLS_UL = {
    "siren": "siren",
    "denominationUniteLegale": "denomination",
    "sigleUniteLegale": "sigle",
    "denominationUsuelle1UniteLegale": "denomination_usuelle",
    "categorieJuridiqueUniteLegale": "categorie_juridique",
    "activitePrincipaleUniteLegale": "activite_principale",
    "nomenclatureActivitePrincipaleUniteLegale": "nomenclature_activite",
    "trancheEffectifsUniteLegale": "tranche_effectifs",
    "anneeEffectifsUniteLegale": "annee_effectifs",
    "categorieEntreprise": "categorie_entreprise",
    "economieSocialeSolidaireUniteLegale": "economie_sociale_solidaire",
    "societeMissionUniteLegale": "societe_mission",
    "dateCreationUniteLegale": "date_creation",
    "etatAdministratifUniteLegale": "etat_administratif",
    "nicSiegeUniteLegale": "nic_siege",
    "dateDernierTraitementUniteLegale": "date_dernier_traitement",
    "statutDiffusionUniteLegale": "statut_diffusion",
}


# ----------------------------------------------------------------------------- téléchargement
def url_ressource(dataset: str, motifs: list[str]) -> str:
    """Trouve l'URL de la ressource la plus récente dont le titre ou l'URL contient tous les motifs."""
    r = httpx.get(API_DATAGOUV.format(id=dataset), timeout=30, follow_redirects=True)
    r.raise_for_status()
    ress = [x for x in r.json()["resources"]
            if all(m.lower() in (x.get("title", "") + x.get("url", "")).lower() for m in motifs)]
    if not ress:
        raise SystemExit(f"Aucune ressource {motifs} dans le jeu {dataset}")
    ress.sort(key=lambda x: x.get("last_modified") or "", reverse=True)
    return ress[0]["url"]


def telecharger(url: str, dossier: Path) -> Path:
    dossier.mkdir(parents=True, exist_ok=True)
    cible = dossier / url.rsplit("/", 1)[-1]
    if not cible.exists():
        print(f"téléchargement {url}")
        with httpx.stream("GET", url, timeout=None, follow_redirects=True) as r, open(cible, "wb") as f:
            r.raise_for_status()
            for bloc in r.iter_bytes(1 << 20):
                f.write(bloc)
    if cible.suffix == ".zip":
        with zipfile.ZipFile(cible) as z:
            nom = next(n for n in z.namelist() if n.lower().endswith(".csv"))
            csv = dossier / nom
            if not csv.exists():
                z.extract(nom, dossier)
        return csv
    return cible


# ----------------------------------------------------------------------------- lecture
def separateur(chemin: Path) -> str:
    with open(chemin, encoding="utf-8", errors="replace") as f:
        entete = f.readline()
    return ";" if entete.count(";") > entete.count(",") else ","


def scanner(chemin: Path, colonnes: dict[str, str]) -> pl.LazyFrame:
    lf = pl.scan_csv(chemin, separator=separateur(chemin), infer_schema=False, quote_char='"')
    dispo = set(lf.collect_schema().names())
    manquantes = [c for c in colonnes if c not in dispo]
    if manquantes:
        print(f"colonnes absentes dans {chemin.name} (mises à NULL) : {manquantes}")
    return lf.select([pl.col(c).alias(a) if c in dispo else pl.lit(None, pl.Utf8).alias(a)
                      for c, a in colonnes.items()])


def lire_geoloc(chemin: Path, sirets: pl.Series) -> pl.DataFrame:
    """Le dessin du fichier de géolocalisation a varié : on repère les colonnes par nom."""
    lf = pl.scan_csv(chemin, separator=separateur(chemin), infer_schema=False)
    cols = {c.lower(): c for c in lf.collect_schema().names()}

    def col(*cands: str) -> pl.Expr:
        for c in cands:
            if c in cols:
                return pl.col(cols[c])
        return pl.lit(None, pl.Utf8)

    return (
        lf.select(
            col("siret").alias("siret"),
            col("x", "x_l93", "coordonnee_x").alias("x_geo"),
            col("y", "y_l93", "coordonnee_y").alias("y_geo"),
            col("epsg").alias("epsg"),
            col("y_latitude", "latitude", "lat").alias("lat_geo"),
            col("x_longitude", "longitude", "lon").alias("lon_geo"),
            col("qualite_xy").alias("geo_qualite"),
            col("plg_iris", "code_iris", "iris").alias("code_iris"),
        )
        .filter(pl.col("siret").is_in(sirets.implode()))
        .collect()
    )


# ----------------------------------------------------------------------------- transformation
def construire(etab_csv: Path, ul_csv: Path, geo_csv: Path | None, deps: list[str],
               employeurs: bool, exclure_ei: bool) -> tuple[pl.DataFrame, pl.DataFrame]:
    filtre_dep = pl.any_horizontal([pl.col("code_commune").str.starts_with(d) for d in deps])
    f = filtre_dep & (pl.col("etat_administratif") == "A") & (pl.col("statut_diffusion") == "O")
    if employeurs:
        f &= pl.col("caractere_employeur") == "O"
    etab = scanner(etab_csv, COLS_ETAB).filter(f).collect()
    print(f"établissements retenus avant filtre UL : {etab.height}")

    ful = pl.col("siren").is_in(etab["siren"].unique().implode()) & (pl.col("statut_diffusion") == "O")
    if exclure_ei:
        ful &= pl.col("categorie_juridique") != "1000"
    ul = scanner(ul_csv, COLS_UL).filter(ful).collect()
    etab = etab.filter(pl.col("siren").is_in(ul["siren"].implode()))
    print(f"unités légales : {ul.height} ; établissements : {etab.height}")

    # géolocalisation
    to_wgs = {}

    def vers_wgs(x: pl.Series, y: pl.Series, epsg: pl.Series) -> tuple[list, list]:
        lats, lons = [], []
        for xi, yi, ei in zip(x.to_list(), y.to_list(), epsg.to_list()):
            try:
                xf, yf = float(xi), float(yi)
            except (TypeError, ValueError):
                lats.append(None); lons.append(None); continue
            code = int(ei) if ei not in (None, "") else 2154
            t = to_wgs.setdefault(code, Transformer.from_crs(code, 4326, always_xy=True))
            lon, lat = t.transform(xf, yf)
            lats.append(lat); lons.append(lon)
        return lats, lons

    if geo_csv is not None:
        geo = lire_geoloc(geo_csv, etab["siret"])
        etab = etab.join(geo, on="siret", how="left")
    else:
        etab = etab.with_columns([pl.lit(None, pl.Utf8).alias(c) for c in
                                  ("x_geo", "y_geo", "epsg", "lat_geo", "lon_geo", "geo_qualite", "code_iris")])

    lat_g, lon_g = vers_wgs(etab["x_geo"], etab["y_geo"], etab["epsg"])
    lat_s, lon_s = vers_wgs(etab["x_stock"], etab["y_stock"], pl.Series([None] * etab.height))
    etab = etab.with_columns(
        pl.Series("lat_g", lat_g, pl.Float64), pl.Series("lon_g", lon_g, pl.Float64),
        pl.Series("lat_s", lat_s, pl.Float64), pl.Series("lon_s", lon_s, pl.Float64),
        pl.col("lat_geo").cast(pl.Float64, strict=False), pl.col("lon_geo").cast(pl.Float64, strict=False),
    ).with_columns(
        pl.coalesce("lat_geo", "lat_g", "lat_s").alias("lat"),
        pl.coalesce("lon_geo", "lon_g", "lon_s").alias("lon"),
        pl.when(pl.col("lat_geo").is_not_null() | pl.col("lat_g").is_not_null()).then(pl.lit("insee_geoloc"))
          .when(pl.col("lat_s").is_not_null()).then(pl.lit("insee_stock"))
          .otherwise(pl.lit(None)).alias("geo_source"),
        pl.coalesce(pl.col("x_geo").cast(pl.Float64, strict=False), pl.col("x_stock").cast(pl.Float64, strict=False)).alias("x_l93"),
        pl.coalesce(pl.col("y_geo").cast(pl.Float64, strict=False), pl.col("y_stock").cast(pl.Float64, strict=False)).alias("y_l93"),
    )
    print("géolocalisation :", dict(etab["geo_source"].fill_null("aucune").value_counts().iter_rows()))

    aujourd_hui = dt.date.today()
    etab = etab.with_columns(
        (pl.col("est_siege").str.to_lowercase() == "true").alias("est_siege"),
        pl.col("annee_effectifs").cast(pl.Int16, strict=False),
        pl.col("date_creation").str.to_date("%Y-%m-%d", strict=False),
        pl.when(pl.col("tranche_effectifs").is_in(["", None])).then(pl.lit("NN"))
          .otherwise(pl.col("tranche_effectifs")).alias("tranche_effectifs"),
        pl.lit(aujourd_hui).alias("date_import"),
    ).select(
        "siret", "siren", "nic", "est_siege", "enseigne", "denomination_usuelle", "activite_principale",
        "nomenclature_activite", "activite_principale_naf25", "tranche_effectifs", "annee_effectifs",
        "caractere_employeur", "date_creation", "etat_administratif", "numero_voie", "indice_repetition",
        "type_voie", "libelle_voie", "complement_adresse", "code_postal", "code_commune", "libelle_commune",
        "x_l93", "y_l93", "lat", "lon", "geo_source", "geo_qualite", "code_iris", "date_import",
    )
    ul = ul.with_columns(
        pl.col("annee_effectifs").cast(pl.Int16, strict=False),
        pl.col("date_creation").str.to_date("%Y-%m-%d", strict=False),
        pl.col("date_dernier_traitement").str.to_datetime(strict=False),
        (pl.col("economie_sociale_solidaire") == "O").alias("economie_sociale_solidaire"),
        (pl.col("societe_mission") == "O").alias("societe_mission"),
        pl.when(pl.col("tranche_effectifs").is_in(["", None])).then(pl.lit("NN"))
          .otherwise(pl.col("tranche_effectifs")).alias("tranche_effectifs"),
        pl.lit(aujourd_hui).alias("date_import"),
    ).drop("statut_diffusion")
    return ul, etab


# ----------------------------------------------------------------------------- écriture
def copier(cur, table: str, df: pl.DataFrame, cle: str) -> None:
    """Upsert via table temporaire + COPY (rapide, idempotent, ne casse pas les FK du CRM)."""
    tmp = f"tmp_{table.split('.')[-1]}"
    cols = ", ".join(df.columns)
    cur.execute(f"CREATE TEMP TABLE {tmp} (LIKE {table} INCLUDING DEFAULTS) ON COMMIT DROP")
    cur.execute(f"ALTER TABLE {tmp} DROP COLUMN IF EXISTS departement, DROP COLUMN IF EXISTS adresse")
    buf = io.BytesIO()
    df.write_csv(buf, null_value="\\N")
    buf.seek(0)
    with cur.copy(f"COPY {tmp} ({cols}) FROM STDIN WITH (FORMAT csv, HEADER true, NULL '\\N')") as cp:
        cp.write(buf.read())
    maj = ", ".join(f"{c} = EXCLUDED.{c}" for c in df.columns if c != cle)
    cur.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM {tmp} ON CONFLICT ({cle}) DO UPDATE SET {maj}")
    print(f"{table} : {cur.rowcount} lignes insérées ou mises à jour")


def centroides_communes(cur) -> None:
    cur.execute("""
        UPDATE sirene.etablissements e
        SET lat = c.lat, lon = c.lon, geo_source = 'centroide_commune'
        FROM ref.communes c
        WHERE e.lat IS NULL AND c.code_insee = e.code_commune""")
    print(f"repli centroïde de commune : {cur.rowcount} établissements")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--departements", default="29,56")
    ap.add_argument("--etab"), ap.add_argument("--ul"), ap.add_argument("--geo")
    ap.add_argument("--dossier", default="data/sirene")
    ap.add_argument("--inclure-non-employeurs", action="store_true")
    ap.add_argument("--inclure-ei", action="store_true")
    ap.add_argument("--parquet-seulement", action="store_true")
    ap.add_argument("--dsn", default=os.getenv("DATABASE_URL"))
    a = ap.parse_args()
    deps = [d.strip() for d in a.departements.split(",") if d.strip()]
    dossier = Path(a.dossier)

    etab_csv = Path(a.etab) if a.etab else telecharger(url_ressource(DATASET_STOCK, ["StockEtablissement", "utf8"]), dossier)
    ul_csv = Path(a.ul) if a.ul else telecharger(url_ressource(DATASET_STOCK, ["StockUniteLegale", "utf8"]), dossier)
    geo_csv = Path(a.geo) if a.geo else None
    if geo_csv is None:
        try:
            geo_csv = telecharger(url_ressource(DATASET_GEO, ["Geolocalisation", "utf8"]), dossier)
        except Exception as exc:  # noqa: BLE001 — repli sur les coordonnées du stock
            print(f"fichier de géolocalisation indisponible ({exc}) : repli sur les coordonnées du stock")

    ul, etab = construire(etab_csv, ul_csv, geo_csv, deps, not a.inclure_non_employeurs, not a.inclure_ei)
    dossier.mkdir(parents=True, exist_ok=True)
    ul.write_parquet(dossier / "unites_legales.parquet")
    etab.write_parquet(dossier / "etablissements.parquet")
    if a.parquet_seulement:
        return

    import psycopg

    with psycopg.connect(a.dsn) as cnx, cnx.cursor() as cur:
        copier(cur, "sirene.unites_legales", ul, "siren")
        copier(cur, "sirene.etablissements", etab, "siret")
        centroides_communes(cur)
        cur.execute("UPDATE ref.meta SET valeur = %s WHERE cle = 'millesime_sirene'",
                    (f"{etab_csv.name} chargé le {dt.date.today():%d/%m/%Y}",))


if __name__ == "__main__":
    main()
