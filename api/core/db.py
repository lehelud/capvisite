"""Accès Postgres. Même garde-fou que le chatbot de conformité, adapté à Postgres et au cloisonnement par CA.

Deux chemins de lecture, tous deux en transaction READ ONLY annulée à la fin :
- `lire()`       : requêtes écrites par NOTRE code (outils), paramétrées, exécutées sous le rôle capvisite_agent ;
- `sql_query()`  : requête écrite par le LLM, validée par le garde-fou, même rôle, résultat plafonné.
Dans les deux cas `app.id_ca` est positionné par l'application à partir de la session, jamais par le LLM.
Écritures : uniquement `ecrire()` (rôle capvisite_app, tables app.*).
"""

from __future__ import annotations

import datetime as dt
import decimal
import re
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from api.core import config

ROLE_AGENT = "capvisite_agent"
ROLE_APP = "capvisite_app"

INTERDITS = re.compile(
    r"\b(insert|update|delete|merge|drop|alter|create|grant|revoke|copy|call|do|set|reset|truncate|into|lock|"
    r"listen|notify|vacuum|prepare|execute|deallocate|discard|set_config|current_setting|pg_\w+|dblink|lo_\w+)\b",
    re.I,
)
# Seules les vues agent.* sont lisibles ; dans ref, seules trois fonctions sont autorisées.
SCHEMA_QUALIFIE = re.compile(r"\b(\w+)\s*\.\s*(\w+)\s*(\()?", re.I)
SCHEMAS_INTERDITS = {"ref", "crm", "sirene", "rag", "app", "public", "pg_catalog", "information_schema", "pg_toast"}
FONCTIONS_REF = {"distance_km", "date_reference", "regle"}
MESSAGE_REFUS = "Seules les requêtes SELECT/WITH sur les vues agent.* sont autorisées."


class Rollback(Exception):
    pass


# ----------------------------------------------------------------------------- garde-fou
def verifier_requete(requete: str) -> str | None:
    """Renvoie un message d'erreur si la requête n'est pas un unique SELECT/WITH sur agent.*, sinon None."""
    q = (requete or "").strip().rstrip(";").strip()
    if not q or ";" in q or not re.match(r"^\s*\(?\s*(select|with)\b", q, re.I):
        return MESSAGE_REFUS
    if "--" in q or "/*" in q:
        return "Les commentaires SQL ne sont pas autorisés."
    if INTERDITS.search(q):
        return MESSAGE_REFUS
    sans_chaines = re.sub(r"'(?:[^']|'')*'", "''", q)
    for schema, objet, paren in SCHEMA_QUALIFIE.findall(sans_chaines):
        s = schema.lower()
        if s in SCHEMAS_INTERDITS and not (s == "ref" and paren and objet.lower() in FONCTIONS_REF):
            return f"Accès refusé à {schema}.{objet} : {MESSAGE_REFUS}"
    return None


# ----------------------------------------------------------------------------- sérialisation
def jsonable(v: Any) -> Any:
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, dt.datetime):
        return v.isoformat(timespec="minutes")
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, dt.time):
        return v.strftime("%H:%M")
    if isinstance(v, dt.timedelta):
        return round(v.total_seconds() / 60)
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, memoryview | bytes):
        return None
    return v


# ----------------------------------------------------------------------------- connexion
def _connecter():
    import psycopg
    from psycopg.rows import dict_row

    if not config.DATABASE_URL:
        raise RuntimeError("DATABASE_URL non configurée")
    return psycopg.connect(config.DATABASE_URL, row_factory=dict_row, connect_timeout=10)


@contextmanager
def connexion() -> Iterator[Any]:
    cnx = _connecter()
    try:
        yield cnx
    finally:
        cnx.close()


def _lecture_cloisonnee(
    requete: str, params: Sequence[Any] | dict | None, id_ca: str | None, role: str, max_lignes: int | None = None
) -> list[dict]:
    from psycopg import sql

    with connexion() as cnx:
        try:
            with cnx.transaction():
                cnx.execute("SET TRANSACTION READ ONLY")
                cnx.execute("SET LOCAL statement_timeout = '5s'")
                cnx.execute(sql.SQL("SET LOCAL app.id_ca = {}").format(sql.Literal(id_ca or "")))
                cnx.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
                cur = cnx.execute(requete, params)
                lignes = cur.fetchmany(max_lignes) if max_lignes else cur.fetchall()
                raise Rollback()  # rien n'est jamais écrit
        except Rollback:
            pass
    return [jsonable(dict(r)) for r in lignes]


def lire(requete: str, params: Sequence[Any] | dict | None = None, id_ca: str | None = None) -> list[dict]:
    """Requête écrite par l'application (paramétrée), sur les vues agent.*, cloisonnée sur id_ca."""
    return _lecture_cloisonnee(requete, params, id_ca, ROLE_AGENT)


def lire_app(requete: str, params: Sequence[Any] | dict | None = None) -> list[dict]:
    """Lecture hors cloisonnement, réservée aux métadonnées non sensibles (liste des personas, schéma)."""
    with connexion() as cnx:
        try:
            with cnx.transaction():
                cnx.execute("SET TRANSACTION READ ONLY")
                lignes = cnx.execute(requete, params).fetchall()
                raise Rollback()
        except Rollback:
            pass
    return [jsonable(dict(r)) for r in lignes]


def ecrire(requete: str, params: Sequence[Any] | dict | None = None) -> None:
    """Écriture applicative (app.* uniquement : journal, cache, tournées), sous le rôle capvisite_app."""
    from psycopg import sql

    with connexion() as cnx, cnx.transaction():
        cnx.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(ROLE_APP)))
        cnx.execute(requete, params)


def sql_query(requete: str, id_ca: str) -> dict:
    """Outil exposé au LLM : un seul SELECT/WITH sur agent.*, lecture seule, plafonné, cloisonné."""
    erreur = verifier_requete(requete)
    if erreur:
        return {"error": erreur}
    plafond = int(regle("max_resultats_recherche"))
    q = requete.strip().rstrip(";")
    enveloppe = f"SELECT * FROM (\n{q}\n) AS r LIMIT {plafond + 1}"
    try:
        lignes = _lecture_cloisonnee(enveloppe, None, id_ca, ROLE_AGENT)
    except Exception as e:  # noqa: BLE001 — l'erreur SQL revient au LLM pour qu'il corrige sa requête
        return {"error": f"Erreur SQL : {str(e).splitlines()[0][:300]}", "sql": q}
    return {
        "sql": q,
        "count": min(len(lignes), plafond),
        "tronque": len(lignes) > plafond,
        "lignes": lignes[:plafond],
        "source": config.SOURCE_MIXTE,
    }


# ----------------------------------------------------------------------------- paramètres
_cache_regles: dict[str, Any] = {"t": 0.0, "regles": {}, "meta": {}}
DUREE_CACHE_S = 300


def _charger_parametres() -> None:
    if time.time() - _cache_regles["t"] < DUREE_CACHE_S and _cache_regles["regles"]:
        return
    regles = lire_app("SELECT cle, valeur FROM ref.regles_metier")
    meta = lire_app("SELECT cle, valeur FROM ref.meta")
    _cache_regles.update(
        t=time.time(), regles={r["cle"]: r["valeur"] for r in regles}, meta={r["cle"]: r["valeur"] for r in meta}
    )


def regle(cle: str) -> float:
    """Valeur d'une règle métier. Lève KeyError si elle manque : aucun seuil de repli dans le code."""
    _charger_parametres()
    return float(_cache_regles["regles"][cle])


def meta(cle: str) -> str | None:
    _charger_parametres()
    return _cache_regles["meta"].get(cle)


def date_reference() -> dt.date:
    v = meta("date_reference")
    if not v:
        raise KeyError("meta.date_reference absente")
    return dt.date.fromisoformat(v)


def source_sirene() -> str:
    return f"{config.SOURCE_SIRENE} ({meta('millesime_sirene') or 'millésime non renseigné'})"
