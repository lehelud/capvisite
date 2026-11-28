"""API FastAPI (Service Python Vercel). Le navigateur n'appelle que ces routes : aucun secret côté client.

Routes :
  GET  /api/sante                 état (backend LLM, base)
  GET  /api/personas              les 6 CA fictifs du sélecteur « Je suis… »
  POST /api/session               choisit un persona -> cookie signé
  GET  /api/moi                   CA courant et point de départ
  GET  /api/portefeuille          points de la carte (sans LLM)
  GET  /api/entreprises/{siren}   fiche entreprise (sans LLM)
  POST /api/chat                  agent, réponse en SSE
"""

from __future__ import annotations

import json
import queue
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # racine du dépôt (imports api.*)

from api.core import config  # noqa: E402, I001 — EN PREMIER : charge .env.local avant que llm.py lise LLM_*

from fastapi import FastAPI, HTTPException, Request, Response  # noqa: E402
from fastapi.responses import StreamingResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from api.core import agent, db, llm, ratelimit, session  # noqa: E402
from api.tools import portefeuille  # noqa: E402

app = FastAPI(title="CapVisite", docs_url=None, redoc_url=None)

BANDEAU = "Démonstration — entreprises réelles (Insee, Sirene), relation commerciale simulée"


@app.middleware("http")
async def entetes(request: Request, call_next):
    reponse = await call_next(request)
    reponse.headers["X-Robots-Tag"] = "noindex, nofollow"  # ne pas associer une vraie entreprise à un faux contrat
    reponse.headers["Cache-Control"] = "no-store"
    return reponse


def _session(request: Request) -> dict:
    s = session.lire(request.cookies.get(session.NOM_COOKIE))
    if not s:
        raise HTTPException(401, "Choisissez d'abord un persona (« Je suis… »).")
    return s


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return session.empreinte_ip(fwd.split(",")[0].strip() or (request.client.host if request.client else None))


@app.get("/api/sante")
def sante() -> dict:
    try:
        db.lire_app("SELECT 1 AS ok")
        base = "ok"
    except Exception as e:  # noqa: BLE001
        base = f"indisponible ({type(e).__name__})"
    return {"llm_backend": llm.BACKEND, "llm_modele": llm.MODEL, "base": base, "bandeau": BANDEAU}


@app.get("/api/personas")
def personas() -> list[dict]:
    return db.lire_app(
        "SELECT ca.id_ca, ca.prenom, ca.nom, ca.departements, ag.nom AS agence "
        "FROM crm.charges_affaires ca JOIN crm.agences ag USING (id_agence) ORDER BY ca.id_ca"
    )


class ChoixPersona(BaseModel):
    id_ca: str = Field(pattern=r"^CA\d{2}$")


@app.post("/api/session")
def choisir_persona(choix: ChoixPersona, request: Request, response: Response) -> dict:
    if not any(p["id_ca"] == choix.id_ca for p in personas()):
        raise HTTPException(404, "Persona inconnu.")
    response.set_cookie(
        session.NOM_COOKIE,
        session.creer(choix.id_ca),
        max_age=session.DUREE_S,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )
    return {"id_ca": choix.id_ca}


@app.get("/api/moi")
def moi(request: Request) -> dict:
    s = _session(request)
    ca = db.lire("SELECT * FROM agent.ca", id_ca=s["id_ca"])
    return {"ca": ca[0] if ca else None, "date_reference": db.meta("date_reference"), "source": db.source_sirene()}


@app.get("/api/portefeuille")
def carte_portefeuille(request: Request) -> dict:
    s = _session(request)
    lignes = db.lire(
        "SELECT id_compte, siren, raison_sociale, commune, statut, non_attribue, libelle_tranche_entreprise, "
        "libelle_naf, a_sante, a_prevoyance, a_epargne, a_retraite, prochaine_echeance, date_dernier_contact, "
        "geo_source, lat, lon FROM agent.comptes WHERE lat IS NOT NULL",
        id_ca=s["id_ca"],
    )
    return {"comptes": lignes, "count": len(lignes), "source": f"{db.source_sirene()} ; relation commerciale simulée"}


@app.get("/api/entreprises/{siren}")
def fiche(siren: str, request: Request) -> dict:
    s = _session(request)
    out = portefeuille.get_fiche_entreprise(s["id_ca"], siren=siren)
    if "error" in out:
        raise HTTPException(404, out["error"])
    return out


class MessageChat(BaseModel):
    message: str = Field(min_length=1)
    historique: list[dict] = Field(default_factory=list)


_FIN_FLUX = object()


def _dans_un_thread(generateur):
    """Exécute tout le générateur de l'agent dans UN seul thread : llm.usage() est local au thread, et Starlette
    itère un générateur synchrone depuis des threads différents (le compteur de tokens serait faussé)."""
    file: queue.Queue = queue.Queue()

    def producteur():
        try:
            for evt in generateur:
                file.put(evt)
        except Exception as e:  # noqa: BLE001
            file.put({"type": "erreur", "code": "interne", "texte": f"Erreur interne ({type(e).__name__})."})
        finally:
            file.put(_FIN_FLUX)

    threading.Thread(target=producteur, daemon=True).start()
    while (evt := file.get()) is not _FIN_FLUX:
        yield evt


def _sse(evt: dict) -> str:
    return f"data: {json.dumps(evt, ensure_ascii=False, default=str)}\n\n"


@app.post("/api/chat")
def chat(corps: MessageChat, request: Request) -> StreamingResponse:
    s = _session(request)
    ip = _ip(request)
    message = corps.message.strip()[: config.MAX_LONGUEUR_MESSAGE]

    def flux():
        refus = ratelimit.verifier_visiteur(s["session"], ip) or ratelimit.verifier_quota_llm(
            agent.budget(agent.intention(message))
        )
        if refus:
            ratelimit.journaliser("quota", s["id_ca"], s["session"], {"ip": ip})
            yield _sse({"type": "erreur", "code": "quota", "texte": refus})
            return
        ratelimit.journaliser("chat", s["id_ca"], s["session"], {"ip": ip, "longueur": len(message)})
        dernier = {}
        for evt in _dans_un_thread(agent.run(agent.Session(s["id_ca"], s["session"]), message, corps.historique)):
            if evt["type"] == "fin":
                dernier = evt
            yield _sse(evt)
        ratelimit.journaliser(
            "llm",
            s["id_ca"],
            s["session"],
            {
                "tokens": dernier.get("tokens", 0),
                "appels": dernier.get("appels_llm", 0),
                "intention": dernier.get("intention"),
                "secondes": dernier.get("secondes"),
            },
        )

    return StreamingResponse(flux(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
