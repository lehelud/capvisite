# CapVisite

**Copilote agentique de tournée pour chargé d'affaires entreprises** : à partir d'une demande en langage naturel
(« Prépare ma tournée de jeudi autour de Vannes, priorité aux clients santé sans prévoyance »), CapVisite cherche
dans le portefeuille, justifie chaque choix preuves à l'appui, trace la tournée sur une carte et la laisse modifier
par dialogue.

> **Démonstration — entreprises réelles (Insee, Sirene), relation commerciale simulée.**
> Les entreprises (SIREN, dénomination, adresse, activité, tranche d'effectifs, position) viennent de la base
> Sirene de l'Insee, diffusée sous Licence Ouverte Etalab 2.0. La « Mutuelle Exemplia », ses chargés d'affaires et
> **toute la relation commerciale** (statut client/prospect, contrats, interlocuteurs, comptes rendus, alertes) sont
> **fictifs** et générés avec une graine. Aucune information affichée ne décrit un fait réel sur une entreprise.

Même principe que le chatbot de conformité du même hackathon : **IA agentique + RAG, même LLM**. Chaque chiffre vient
d'un outil (requête SQL, solveur, règle métier), chaque recommandation d'une source.

---

## Sommaire

1. [État d'avancement](#1-état-davancement)
2. [Architecture](#2-architecture)
3. [Règles de conception](#3-règles-de-conception)
4. [Installation locale](#4-installation-locale)
5. [Base de données et chargement des données](#5-base-de-données-et-chargement-des-données)
6. [Variables d'environnement](#6-variables-denvironnement)
7. [Déploiement sur Vercel](#7-déploiement-sur-vercel)
8. [API](#8-api)
9. [Tests et contrôles](#9-tests-et-contrôles)
10. [Quotas et application publique](#10-quotas-et-application-publique)
11. [Données, licence et RGPD](#11-données-licence-et-rgpd)
12. [Arborescence](#12-arborescence)
13. [Dépannage](#13-dépannage)

---

## 1. État d'avancement

| Jalon | Contenu | État |
|---|---|---|
| J1 | Schéma Postgres, chargement Sirene de la zone (29, 56), CRM fictif, squelette Vercel, carte du portefeuille | **Fait** : base chargée (48 411 établissements, 1 200 comptes simulés), front Next.js `web/` (persona, chat, carte MapLibre, fiche, liste des résultats) |
| J2 | `llm.py` copié, agent en mode recherche : `describe_schema`, `sql_query`, `search_portefeuille`, `get_fiche_entreprise` | **Fait** (testé sans réseau, pas encore contre Groq ni une vraie base) |
| J3 | openrouteservice (matrix, optimization, directions), `planifier_jour`, tracé, repli haversine | À faire |
| J4 | Score de pertinence, RAG plein texte sur les comptes rendus, raisons et sources affichées | À faire |
| J5 | `planifier_semaine`, vue semaine, glisser-déposer entre jours | À faire |
| J6 | Modification conversationnelle, exports (.ics, PDF, liens GPS), évaluation, démo | À faire |

Aujourd'hui l'agent répond aux demandes de **recherche** et d'**explication**. Pour une demande de tournée, de
semaine ou de modification, il répond que la fonction arrive à un jalon ultérieur, **sans consommer de token**.

## 2. Architecture

```
Navigateur ─► service « web » (Next.js, React, MapLibre GL : web/)
   │  chat (SSE) + état de la tournée (JSON)
   ▼
/api/*  (FastAPI, Service Python Vercel : api/index.py)
   ├─ /api/chat  ─► agent.run(session, message)
   │                 ├─ intention : RECHERCHER | EXPLIQUER | CONSTRUIRE_JOUR | CONSTRUIRE_SEMAINE | MODIFIER
   │                 ├─ llm_garde.chat (budget de tokens, 429)  ─►  llm.chat (copie conforme)  ─►  Groq
   │                 └─ tools/registry.call  ─►  vues agent.* (Postgres, rôle capvisite_agent, id_ca de la session)
   ├─ /api/portefeuille, /api/entreprises/{siren}  routes déterministes, sans LLM
   └─ /api/session, /api/personas                  persona « Je suis… » (cookie signé)
Postgres (Neon) : sirene.* (réel), crm.* (simulé), rag.*, app.* (journal, cache, tournées), ref.* (règles)
openrouteservice : matrix, optimization (VROOM), directions, snap   ← J3
```

Analogie : la base SQL est le **cadastre** (qui, où, combien, quel contrat) ; le RAG est le **carnet de terrain**
(« le DRH part en retraite en mars »). Le cadastre dit *qui* est éligible, le carnet dit *pourquoi y aller maintenant*.

### Parcours d'une demande

1. Le navigateur envoie le message à `/api/chat` avec le cookie de session (persona choisi).
2. L'API vérifie les limites du visiteur (session, empreinte d'IP) et le **quota global du LLM** (Groq est limité au
   niveau de l'organisation) ; si le quota ne permet pas la demande, elle répond tout de suite.
3. L'agent détecte l'intention et ne propose au LLM **que les outils utiles** à cette intention.
4. Chaque appel d'outil reçoit l'`id_ca` **de la session** (jamais celui que proposerait le LLM). La requête s'exécute
   dans une transaction `READ ONLY` sous le rôle `capvisite_agent`, avec `app.id_ca` positionné par l'application,
   puis est annulée.
5. La sortie complète part vers la carte ; le LLM n'en reçoit qu'une version compacte (12 lignes aux colonnes utiles, 3 000 caractères).
6. La réponse est streamée en SSE : `statut`, `outil` (avec le SQL exécuté et la source), `resultats`, `reponse`,
   `fin` (tokens, appels LLM, durée).

## 3. Règles de conception

Le détail est dans [CLAUDE.md](CLAUDE.md) (lu par Claude Code à chaque session). En bref :

- **Même LLM que le chatbot de conformité** : tout passe par [api/core/llm.py](api/core/llm.py), copie conforme
  (vérifiée par un test). Changer de modèle = changer les variables d'environnement, jamais le code.
- **Cloisonnement** : un chargé d'affaires ne voit que ses comptes et les prospects non attribués de son secteur.
  Le filtre est dans les vues SQL et dans les outils, jamais confié au LLM.
- **Tout passe par SQL** sur les vues `agent.*`, avec un garde-fou (un seul `SELECT`/`WITH`, pas d'autre schéma,
  pas de `set_config`, pas de commentaire).
- **Aucun chiffre inventé**, **aucun seuil codé en dur** (règles métier dans `ref.regles_metier`, « aujourd'hui » =
  `ref.meta.date_reference`), **le LLM ne calcule pas l'itinéraire** (solveur ORS ou heuristique).
- **Secrets côté serveur uniquement** : aucune clé dans le navigateur, aucune variable `NEXT_PUBLIC_*KEY`.

## 4. Installation locale

### Prérequis

| Outil | Pour | Remarque |
|---|---|---|
| Python ≥ 3.12 | API, scripts, tests | Vercel utilise 3.12 (fichier `.python-version`) |
| PostgreSQL ≥ 15 | base | Neon (gratuit) ou installation locale ; `psql` pour exécuter les fichiers `db/` |
| Node.js ≥ 20 | front Next.js (`web/`), CLI Vercel | testé avec Node 26 et Next 16 |
| Git | | |

### Mise en route (Windows PowerShell)

```powershell
git clone https://github.com/lehelud/capvisite.git
cd capvisite
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m pip install pytest ruff uvicorn polars pyproj fastexcel
Copy-Item .env.example .env.local      # puis renseigner les valeurs (voir § 6)
.\.venv\Scripts\python -m pytest -q    # 75 tests, sans réseau ni base
```

### Mise en route (macOS, Linux, avec uv)

```bash
git clone https://github.com/lehelud/capvisite.git && cd capvisite
uv sync                         # dépendances de l'application + groupe dev
cp .env.example .env.local
uv run pytest -q
```

### Lancer l'application en local

Deux terminaux : l'API FastAPI (port 8000) et le front Next.js (port 3000).

```powershell
.\.venv\Scripts\python -m uvicorn api.index:app --reload --port 8000
```

```powershell
npm --prefix web install
```

```powershell
npm --prefix web run dev
```

Puis ouvrir <http://localhost:3000> et choisir un persona (« Je suis… »). En développement, Next.js relaie `/api/*`
vers `http://127.0.0.1:8000` (`web/next.config.ts`, variable `CAPVISITE_API_LOCALE` pour changer l'adresse) : le
navigateur ne parle qu'à une seule origine, le cookie de session reste interne et aucune clé n'arrive au client.
`npm install` copie aussi le worker de MapLibre dans `web/public/maplibre/` (script `postinstall`), car Turbopack ne
le sert pas tout seul.

L'API seule se vérifie sur <http://127.0.0.1:8000/api/sante>. En local, `api/core/config.py` lit `.env.local` puis `.env`
(sans écraser les variables déjà définies) ; sur Vercel ces fichiers ne sont pas lus.

Exemple de session avec `curl` (une fois la base chargée) :

```bash
curl -c cookies.txt -X POST http://127.0.0.1:8000/api/session -H "Content-Type: application/json" -d '{"id_ca":"CA01"}'
curl -b cookies.txt -N -X POST http://127.0.0.1:8000/api/chat -H "Content-Type: application/json" \
     -d '{"message":"Quels clients santé sans prévoyance ont une échéance dans les 90 jours ?"}'
```

## 5. Base de données et chargement des données

### 5.1 Créer la base

Le plus simple : **Neon** via le Vercel Marketplace (voir § 7.2), qui crée la base et la variable `DATABASE_URL`.
Récupérer cette URL (onglet *Storage* du projet Vercel, ou console Neon) et la mettre dans `.env.local`.

Exécuter les fichiers SQL **dans cet ordre** :

```bash
for f in db/01_schema.sql db/02_vues_agent.sql db/03_securite.sql db/05_seed_ref.sql; do
  psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f $f
done
```

```powershell
foreach ($f in "db/01_schema.sql","db/02_vues_agent.sql","db/03_securite.sql","db/05_seed_ref.sql") { psql $env:DATABASE_URL -v ON_ERROR_STOP=1 -f $f }
```

Sans `psql`, on peut coller le contenu de chaque fichier dans l'éditeur SQL de la console Neon, dans le même ordre.

| Fichier | Contenu |
|---|---|
| `db/01_schema.sql` | schémas `ref`, `sirene`, `crm`, `rag`, `app`, tables, index, fonctions `ref.date_reference()`, `ref.regle()`, `ref.distance_km()`, `app.ca_courant()` |
| `db/02_vues_agent.sql` | vues `agent.*` filtrées sur le chargé d'affaires courant |
| `db/03_securite.sql` | rôles `capvisite_agent` (lecture des vues) et `capvisite_app` (écriture `app.*`) |
| `db/04_pgvector_optionnel.sql` | recherche sémantique, **non utilisé** (Groq ne sert pas d'embeddings ici) |
| `db/05_seed_ref.sql` | date de référence, règles métier, poids du score, tranches, sections NAF, fériés, agences et CA fictifs |

Sur Neon, `03_securite.sql` peut afficher « REVOKE set_config impossible » : c'est prévu, le garde-fou applicatif
reste la barrière.

### 5.2 Charger les référentiels et Sirene (en local, une fois)

Ces scripts tournent **en local** (ou sur RHODS), jamais sur Vercel : seules les lignes de la zone partent dans la base.

```bash
# Communes (API Géo) et sous-classes NAF rév. 2 (fichier Insee naf2008_liste_n5.xls, à télécharger sur insee.fr)
python scripts/load_ref.py --departements 29,56 --naf data/ref/naf2008_liste_n5.xls

# Stock Sirene + géolocalisation Insee (téléchargement de plusieurs Go dans data/sirene/, filtré sur la zone)
python scripts/load_sirene.py --departements 29,56

# CRM simulé (1 200 comptes rattachés aux vrais SIREN de la zone) + data/_manifest_pieges.json
python scripts/generate_crm.py --seed 42 --n 1200
```

Filtres Sirene appliqués : établissements actifs et employeurs, statut de diffusion « O » uniquement (unité légale et
établissement), hors entrepreneurs individuels (catégorie juridique 1000). Tranche vide → `NN`, conservée.

`generate_crm.py` refuse d'écrire si le CRM existe déjà ; `--remplacer` l'efface (ainsi que les tournées
sauvegardées et les comptes rendus rattachés) avant de régénérer. Le manifeste `data/_manifest_pieges.json` liste les
pièges (homonymes réels, tranches `NN`, contrats résiliés de comptes restés clients, fermetures le mercredi…)
**pour les humains uniquement** : l'agent ne le lit jamais.

**Base variante** (anti-codage en dur) : les vues lisent le schéma `crm` en dur, donc la variante se fait dans une
**autre base** créée avec les mêmes fichiers `db/` :

```bash
python scripts/generate_crm.py --seed 7 --dsn "$DATABASE_URL_VARIANTE"
```

### 5.3 Vérifier le cloisonnement

```sql
BEGIN READ ONLY;
SET LOCAL ROLE capvisite_agent;
SELECT 1 FROM crm.comptes;          -- doit échouer : permission refusée
ROLLBACK;

BEGIN READ ONLY;
SET LOCAL app.id_ca = 'CA01';
SET LOCAL ROLE capvisite_agent;
SELECT statut, count(*) FROM agent.comptes GROUP BY 1;   -- uniquement le portefeuille de CA01
ROLLBACK;
```

## 6. Variables d'environnement

En local : `.env.local` (ignoré par Git). Sur Vercel : *Settings → Environment Variables*. **Ne jamais commiter de clé.**

| Variable | Obligatoire | Exemple / défaut | Rôle |
|---|---|---|---|
| `LLM_BACKEND` | oui | `openai` | backend de `llm.py` (Groq est compatible OpenAI) |
| `LLM_BASE_URL` | oui | `https://api.groq.com/openai/v1` | |
| `LLM_API_KEY` | oui | `gsk_…` | clé Groq, **secrète** |
| `LLM_MODEL` | oui | `openai/gpt-oss-120b` | le même que le chatbot de conformité ; doit gérer l'appel d'outils |
| `LLM_TEMPERATURE` | non | `0` | |
| `LLM_MAX_TOKENS` | non | `1500` | par réponse |
| `DATABASE_URL` | oui | `postgresql://…?sslmode=require` | créée par l'intégration Neon |
| `SESSION_SECRET` | oui | chaîne aléatoire longue | signature du cookie de persona, **secrète** |
| `ORS_API_KEY` | non (J3) | | clé openrouteservice, **secrète** ; sans clé : repli haversine |
| `LLM_BUDGET_TOKENS_JOUR` / `_SEMAINE` / `_AUTRE` | non | `6000` / `15000` / `6000` | budget de tokens par demande |
| `LLM_QUOTA_TOKENS_MIN` / `_JOUR` | non | `8000` / `200000` | quotas Groq de l'organisation |
| `LLM_QUOTA_REQUETES_MIN` / `_JOUR` | non | `30` / `1000` | |
| `LLM_TOKENS_ESTIMES_DEMANDE` | non | `3500` | consommation habituelle réservée sur le quota avant chaque demande |
| `LLM_ATTENTE_429_DEFAUT_S` / `_MAX_S` | non | `5` / `20` | attente unique sur erreur 429 |
| `LIMITE_MESSAGES_SESSION_HEURE` / `LIMITE_MESSAGES_IP_JOUR` | non | `20` / `60` | limites par visiteur |
| `AGENT_MAX_ETAPES`, `AGENT_BUDGET_S` | non | `4`, `50` | boucle agent |
| `MAX_SORTIE_OUTIL`, `MAX_LIGNES_OUTIL_LLM` | non | `3000`, `12` | taille des sorties d'outils renvoyées au LLM |

Générer un `SESSION_SECRET` :

```powershell
.\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Les **seuils métier** (durées de visite, poids du score, amplitude horaire, plafonds) ne sont pas des variables
d'environnement : ils sont dans `ref.regles_metier` (`db/05_seed_ref.sql`).

### Où mettre la clé openrouteservice ?

- **En local** : dans `.env.local`, ligne `ORS_API_KEY=…`.
- **Sur Vercel** : *Settings → Environment Variables*, nom `ORS_API_KEY`, environnements *Production* et *Preview*,
  type **Sensitive**.
- **Jamais** dans le code, dans `.env.example`, dans un fichier commité ni dans le front.

Elle ne sert qu'à partir du jalon J3 (matrices, optimisation, itinéraires). Si une clé a circulé ailleurs (message,
capture d'écran), la régénérer dans le tableau de bord openrouteservice.

## 7. Déploiement sur Vercel

Hébergement : **Vercel Hobby** (prototype non commercial), avec les **Services** de Vercel (bêta, tous plans) : deux
services dans un seul projet, déclarés dans [vercel.json](vercel.json).

| Service | Racine | Rôle |
|---|---|---|
| `web` | `web/` | Next.js : page, carte, chat (aucune logique métier, aucun secret) |
| `api` | `./` | FastAPI, point d'entrée `api.index:app` |

Réécritures : `/api/(.*)` → service `api` (le chemin `/api/...` est transmis tel quel, d'où les routes FastAPI déjà
préfixées), tout le reste → service `web`. Le navigateur ne voit qu'une origine.

### 7.1 Importer le dépôt (sans CLI)

Sur <https://vercel.com/new>, *Import Git Repository* → `lehelud/capvisite`, puis :

| Champ | Valeur |
|---|---|
| Vercel Team | votre équipe (Hobby) |
| Project Name | `capvisite` |
| Root Directory | `./` |
| Application Preset | **Services** si Vercel le propose (la configuration de chaque service vient de `vercel.json`) |
| Build and Output Settings | ne rien changer : chaque service a ses propres commandes |
| Environment Variables | coller le bloc du § 7.3 via *Import .env* ; cadenas (*Sensitive*) sur les clés |

`DATABASE_URL` ne se saisit pas ici : elle est créée par l'intégration Neon (§ 7.2), une fois le projet créé.

### 7.2 Ajouter la base Neon

1. Dans le projet Vercel : *Storage → Create Database → Neon* (Marketplace, offre gratuite), région proche
   (Francfort ou Paris si proposée).
2. Relier la base au projet : Vercel crée `DATABASE_URL` (et d'autres variables Neon).
3. Exécuter les fichiers `db/` puis les scripts de chargement **depuis votre poste** avec cette `DATABASE_URL` (§ 5).

### 7.3 Variables d'environnement

À l'import (ou plus tard dans *Settings → Environment Variables*), coller :

```text
LLM_BACKEND=openai
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-120b
LLM_API_KEY=<clé Groq gsk_…>
SESSION_SECRET=<chaîne aléatoire, voir § 6>
ORS_API_KEY=<clé openrouteservice>
```

Environnements *Production and Preview* ; cadenas (*Sensitive*) sur `LLM_API_KEY`, `SESSION_SECRET` et
`ORS_API_KEY`. Les autres variables du § 6 ont des valeurs par défaut adaptées. Toute modification de variable demande
un **redéploiement** (*Deployments → … → Redeploy*), car `llm.py` lit sa configuration au démarrage.

### 7.4 Déployer et vérifier

Chaque `git push` sur `main` déploie en production ; chaque autre branche donne une préversion.

```text
https://<votre-projet>.vercel.app/api/sante
→ {"llm_backend":"openai","llm_modele":"openai/gpt-oss-120b","base":"ok",…}
```

Si `base` n'est pas `ok`, vérifier `DATABASE_URL` ; si `llm_backend` vaut `mock`, `LLM_API_KEY` manque.
La racine `https://<votre-projet>.vercel.app/` affiche l'application (service `web`).

### 7.5 Avec la CLI (optionnel, nécessite Node.js)

```bash
npm i -g vercel
vercel link
vercel env add LLM_API_KEY        # répéter pour chaque variable
vercel deploy                     # préversion
vercel deploy --prod
```

### 7.6 Limites Vercel à connaître (Hobby)

| Limite | Valeur | Conséquence |
|---|---|---|
| Durée max d'une fonction | 300 s | l'agent s'arrête à `AGENT_BUDGET_S` (50 s) ; cible < 15 s par journée, < 30 s par semaine |
| Taille d'une fonction Python | 500 Mo décompressés | pas d'OR-Tools ni de modèle d'embeddings embarqué ; `polars`/`pyproj` restent en dépendances de dev |
| Corps de requête | 4,5 Mo | la tournée courante envoyée par le navigateur reste en JSON compact |
| Streaming | pris en charge | réponses de `/api/chat` en SSE |

## 8. API

| Méthode | Route | LLM | Description |
|---|---|---|---|
| GET | `/api/sante` | non | backend LLM, modèle, état de la base |
| GET | `/api/personas` | non | les 6 chargés d'affaires fictifs |
| POST | `/api/session` | non | `{"id_ca":"CA01"}` → cookie signé `capvisite_session` (12 h) |
| GET | `/api/moi` | non | chargé d'affaires courant, agence, date de référence, millésime Sirene |
| GET | `/api/portefeuille` | non | comptes du portefeuille avec coordonnées (carte) |
| GET | `/api/entreprises/{siren}` | non | fiche : identité Sirene, contrats (actifs ou résiliés), interactions, alertes, horaires |
| POST | `/api/chat` | oui | `{"message":"…","historique":[…]}` → flux SSE |

Événements SSE de `/api/chat` :

| `type` | Champs |
|---|---|
| `statut` | `texte` (« Analyse de la demande… », « Outil search_portefeuille… »), `intention` |
| `outil` | `nom`, `count`, `sql`, `erreur`, `source` |
| `resultats` | `lignes` (comptes avec coordonnées), `count` |
| `reponse` | `texte` |
| `erreur` | `code` (`quota`, `demo_sollicitee`, `llm`, `interne`), `texte` |
| `fin` | `intention`, `tokens`, `appels_llm`, `secondes` |

Toutes les réponses portent `X-Robots-Tag: noindex, nofollow`.

### Outils de l'agent

| Outil | Rôle |
|---|---|
| `search_portefeuille` | filtres structurés (statut, familles détenues/absentes, secteur, NAF, communes, départements, effectif, rayon ou temps estimé, échéance, ancienneté du contact, nom) → SQL paramétré sur `agent.comptes` ou `agent.univers_prospection` ; signale les tranches non renseignées et les homonymes |
| `get_fiche_entreprise` | fiche complète d'un compte ; un compte d'un autre chargé d'affaires est simplement introuvable |
| `sql_query` | un `SELECT`/`WITH` libre sur `agent.*`, plafonné à `max_resultats_recherche` lignes |
| `describe_schema` | vues `agent.*` et colonnes (le prompt contient déjà un schéma résumé) |

## 9. Tests et contrôles

```powershell
.\.venv\Scripts\python -m pytest -q      # sans réseau : LLM simulé, base simulée
.\.venv\Scripts\ruff check .
.\.venv\Scripts\ruff format --check api tests scripts/generate_crm.py
```

Les tests couvrent : le garde-fou SQL (requêtes acceptées et refusées), le SQL généré par `search_portefeuille`,
l'injection de l'`id_ca` de session, le contrat résilié non détenu, le compactage des sorties, `llm_garde`
(429 avec une seule attente, abandon si le délai ne le permet pas, budget de tokens), la boucle agent, la route SSE,
la signature du cookie, le générateur de CRM (déterminisme, cloisonnement, effectifs plafonnés, RDV faisables,
pièges), et les contrôles du § 13 de CLAUDE.md : `llm.py` identique à celui du chatbot de conformité, aucun autre
client LLM, aucun SIREN en dur dans `api/`, aucune mention d'une mutuelle réelle.

Reste à écrire : l'évaluation de bout en bout (`eval/eval_local.py`, scénarios du § 11 de CLAUDE.md) contre une vraie
base et le vrai LLM.

## 10. Quotas et application publique

Le **plan gratuit Groq** est le goulot (ordre de grandeur pour `openai/gpt-oss-120b`, à revérifier dans la console) :
30 requêtes/min, 1 000/jour, **8 000 tokens/min, 200 000 tokens/jour, pour toute l'organisation**. Concrètement,
environ deux demandes par minute et quelques dizaines de demandes « journée » par jour, tous visiteurs confondus.

Ce que fait l'application :

- **budget par demande** : 6 000 tokens (journée, recherche), 15 000 (semaine), vérifié avant chaque appel ;
- **prompt court et stable**, schéma résumé, seuls les outils de l'intention, sorties d'outils compactées ;
- **quota global** compté dans `app.journal` (les fonctions Vercel ne gardent pas d'état) : une demande qui ne
  tiendrait pas dans le reste du quota est refusée d'emblée ;
- **erreur 429** : une seule attente `retry-after` (plafonnée, si le délai le permet) via `api/core/llm_garde.py`,
  puis « Démo très sollicitée, réessayez dans une minute » ;
- **boutons de la carte sans LLM** (retirer, verrouiller, déplacer) : ils ne consomment aucun token ;
- **limites par visiteur** : messages par session et par heure, par empreinte d'IP et par jour (l'IP n'est jamais
  stockée en clair) ; longueur de message plafonnée.

À noter : le client OpenAI créé par `llm.py` refait déjà lui-même jusqu'à deux tentatives sur un 429. On ne peut pas le
désactiver sans modifier `llm.py` (copie conforme) ; `llm_garde` en tient compte en mesurant le temps écoulé.

## 11. Données, licence et RGPD

- **Sirene** : Insee, Licence Ouverte Etalab 2.0. L'interface affiche « Source : Insee, Sirene (millésime) » et
  chaque fiche le rappelle. Seules des personnes morales en diffusion publique (« O ») sont chargées ; ni
  entrepreneurs individuels, ni dirigeants, ni interlocuteurs nommés.
- **Relation simulée** : chaque fiche dit « relation commerciale simulée ». Aucun fait négatif inventé (litige,
  impayé, réclamation) ; les alertes restent neutres (échéance, S/P, demande de devis, évolution d'effectif).
- **Pas d'indexation** : `noindex` sur toutes les réponses, pour qu'aucun moteur n'associe une vraie entreprise à un
  faux contrat.
- **Minimisation** : pas de donnée de santé des salariés, seulement des agrégats de contrat ; le journal ne contient
  jamais le texte des messages.
- **Rafraîchissement** : recharger Sirene régulièrement ; une entreprise passée en diffusion partielle disparaît au
  chargement suivant, avec son compte simulé.
- **L'application propose, le chargé d'affaires valide** : ni e-mail ni prise de rendez-vous automatiques.

## 12. Arborescence

```
capvisite/
├─ CLAUDE.md                 consignes de conception (lues par Claude Code)
├─ README.md
├─ vercel.json               Services Vercel (web, api) et réécritures
├─ pyproject.toml            dépendances (uv), point d'entrée Vercel, ruff, pytest
├─ requirements.txt          dépendances de l'application (lu par Vercel)
├─ .python-version           3.12
├─ .env.example              modèle de variables d'environnement (aucune vraie clé)
├─ api/
│  ├─ index.py               FastAPI : routes /api/*
│  ├─ core/
│  │  ├─ llm.py              COPIE CONFORME du llm.py du chatbot de conformité
│  │  ├─ llm_garde.py        budget de tokens, 429 (une attente puis « démo très sollicitée »)
│  │  ├─ agent.py            prompt, intention, boucle d'outils, événements SSE
│  │  ├─ db.py               Postgres : garde-fou SQL, lectures cloisonnées, règles métier
│  │  ├─ config.py           variables d'environnement (+ lecture de .env.local en local)
│  │  ├─ ratelimit.py        quotas LLM globaux, limites par visiteur, journal
│  │  └─ session.py          cookie de persona signé, empreinte d'IP
│  └─ tools/
│     ├─ registry.py         schémas des outils, appel avec id_ca de session, compactage
│     └─ portefeuille.py     describe_schema, sql_query, search_portefeuille, get_fiche_entreprise
├─ db/                       01_schema … 05_seed_ref (voir § 5.1)
├─ scripts/
│  ├─ load_ref.py            communes (API Géo), NAF rév. 2
│  ├─ load_sirene.py         stock Sirene + géolocalisation Insee, filtré sur la zone
│  └─ generate_crm.py        CRM simulé déterministe + manifeste des pièges
├─ tests/                    75 tests sans réseau
└─ web/                      service Next.js (front)
   ├─ app/
   │  ├─ layout.tsx, page.tsx, globals.css
   │  └─ components/          Chat, Carte (MapLibre), FeuilleDeRoute, FicheEntreprise, Pastilles
   ├─ lib/                   types.ts (miroir des réponses de l'API), api.ts (fetch + SSE), format.ts
   ├─ scripts/copier-maplibre.mjs   copie du worker MapLibre (postinstall)
   └─ next.config.ts         relais /api en développement, en-tête noindex
```

Écart avec l'arborescence de CLAUDE.md (§ 9) : le front est dans `web/` et non à la racine, car les Services Vercel
demandent une racine par service.

À venir : vue semaine (`SelecteurJour`), `api/routing/` (ORS, semaine, repli), `api/tools/{rag,scoring,geo,tournee,export}.py`,
`scripts/{snap_points,generate_rag}.py`, `eval/`.

## 13. Dépannage

| Symptôme | Cause probable | Solution |
|---|---|---|
| `/api/sante` → `"llm_backend": "mock"` | aucune clé LLM | renseigner `LLM_API_KEY` (et `LLM_BASE_URL`), redéployer |
| `/api/sante` → `"base": "indisponible (RuntimeError)"` | `DATABASE_URL` absente | relier Neon au projet ou compléter `.env.local` |
| `401 Choisissez d'abord un persona` | pas de cookie de session | `POST /api/session` avec un `id_ca` |
| `RuntimeError: SESSION_SECRET non configurée` | variable manquante | en générer une (§ 6) |
| « Démo très sollicitée » | quota Groq (minute) atteint | attendre une minute ; vérifier la consommation dans la console Groq |
| `permission denied for schema crm` dans une requête agent | comportement voulu | l'agent ne lit que `agent.*` |
| `REVOKE set_config impossible` à l'exécution de `03_securite.sql` | Postgres managé sans superutilisateur | normal, le garde-fou applicatif s'applique |
| `crm.comptes n'est pas vide` | CRM déjà généré | `generate_crm.py --remplacer` |
| La racine `/` renvoie `{"detail":"Not Found"}` | le projet Vercel est encore en préréglage FastAPI | *Settings → Build and Deployment → Framework Preset* : Services, puis redéployer |
| Carte grise, erreur « Worker failed to load » | worker MapLibre absent de `web/public/maplibre/` | `npm --prefix web install` (relance le `postinstall`) |
