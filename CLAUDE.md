# CLAUDE.md — CapVisite : copilote agentique de tournée pour chargé d'affaires de mutuelle

Ce fichier est lu par Claude Code à chaque session. Il dit **quoi construire, quelles règles ne jamais
enfreindre, où est chaque chose et comment vérifier son travail**. Réponds et commente en français.

> Application **web publique de démonstration**, déployée sur **Vercel**. Les **entreprises sont réelles** (base
> Sirene de l'Insee, Licence Ouverte) ; la mutuelle (« Mutuelle Exemplia »), ses chargés d'affaires et **toute la
> relation commerciale (CRM) sont fictifs**. Aucune référence à une mutuelle réelle, ni dans le code, ni dans les
> données, ni dans l'interface.

---

## 1. Mission

Donner à un chargé d'affaires (CA) entreprises un copilote qui, à partir d'une demande en langage naturel,
**construit la meilleure tournée de visites pour une journée ou pour la semaine** dans son portefeuille (clients et
prospects), **justifie chaque choix preuves à l'appui**, la **trace sur une carte** et la **laisse modifier** par dialogue.

Analogie : un copilote de rallye. Le pilote (le CA) dit où il veut aller et ce qui compte pour lui ; le copilote
connaît le carnet de route (le CRM), lit les notes de reconnaissance (les comptes rendus de visite, via le RAG)
et annonce l'itinéraire. Le pilote garde le volant : « enlève cette étape », « ajoute celle-là », et le copilote recalcule.

Exemples de demandes :
- « Prépare ma tournée de jeudi autour de Vannes : priorité aux clients santé collective sans prévoyance. »
- « Planifie ma semaine : lundi et mardi dans le Finistère, mercredi après-midi off, le reste autour de Lorient. »
- « Trouve-moi des prospects BTP de plus de 50 salariés à moins de 30 min de l'agence. »
- « Quelles entreprises ont un contrat à échéance dans les 90 jours et que je n'ai pas vues depuis 6 mois ? »
- « Retire Boulangeries Kerlann, ajoute Transports Le Goff mardi à 14 h, et recalcule. »
- « Pourquoi as-tu mis Atelier Morvan en premier ? »

Même principe que le chatbot de conformité du hackathon : **IA agentique + RAG**, **même LLM**, chaque chiffre
vient d'un outil et chaque recommandation d'une source (ligne CRM, compte rendu, règle métier).

## 2. Règles NON NÉGOCIABLES

1. **Même LLM que le chatbot de conformité.** Tout appel LLM passe par `api/core/llm.py`, **copie conforme** du
   `src/llm.py` du pré-kit (fonction `chat`, format de messages et d'outils OpenAI, backends `openai` / `anthropic` /
   `mock`). Mêmes variables d'environnement : `LLM_BACKEND`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY`,
   `LLM_TEMPERATURE`, `LLM_MAX_TOKENS`. Aucun autre client LLM ailleurs (ni SDK IA côté navigateur, ni appel direct
   dans un outil). Changer de modèle = changer les variables d'environnement Vercel, jamais le code.
   Fournisseur : **Groq**, comme sur le chatbot de conformité (API compatible OpenAI, backend `openai`) :
   `LLM_BACKEND=openai`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_API_KEY=gsk_…`,
   `LLM_MODEL` = le même modèle que l'autre projet (il doit gérer l'appel d'outils, ex. `openai/gpt-oss-120b`).
2. **Entreprises réelles, relation fictive.** Les entreprises viennent de la base Sirene de l'Insee (vraies
   dénominations, adresses, NAF, tranches d'effectifs, géolocalisation). Tout ce qui relève de la mutuelle est
   **simulé** : statut client/prospect, contrats, contacts, comptes rendus. L'interface le dit partout
   (« relation commerciale simulée ») et n'affiche aucune information qui laisserait croire à un fait réel sur
   une entreprise (pas de nom d'interlocuteur, pas de faits négatifs inventés).
3. **Cloisonnement du portefeuille.** Un CA ne voit que ses comptes (`id_ca`) et les prospects non attribués de son
   secteur. `id_ca` vient de la session (cookie signé), il est **injecté dans les outils**, jamais passé par le LLM.
4. **Tout passe par SQL, comme dans l'autre application.** L'agent interroge la base avec `describe_schema` et
   `sql_query` (un seul `SELECT`/`WITH`, lecture seule, sur les vues `agent.*`). Les outils métier
   (score, tournée) lisent les mêmes vues.
5. **Aucun chiffre inventé.** Effectifs, contrats, échéances, distances, durées : tout vient d'un outil. Donnée
   manquante → le dire (« effectif non renseigné »). Un effectif tiré d'une tranche Insee est présenté comme une tranche.
6. **Aucun seuil codé en dur.** Durées de visite, poids du score, amplitude horaire, quotas : table `regles_metier`.
   « Aujourd'hui » : `meta.date_reference`.
7. **Le LLM ne calcule pas l'itinéraire.** L'affectation aux jours et l'ordre des visites sortent du solveur
   (openrouteservice, ou heuristique de repli), jamais du modèle.
8. **Tournée toujours faisable.** Horaires d'ouverture, RDV fixés, pause déjeuner, retour à l'agence, demi-journées
   off. Si c'est infaisable, le dire et proposer la meilleure version possible.
9. **Explicabilité.** Chaque étape affiche ses raisons (`raisons: [...]`) et sa source.
10. **Secrets côté serveur.** Clés LLM et openrouteservice uniquement dans les variables d'environnement Vercel,
   jamais exposées au navigateur (pas de préfixe `NEXT_PUBLIC_`). Le navigateur appelle nos routes `/api/*`, qui relaient.
11. **Application publique = quotas protégés.** Plan gratuit Groq (ordre de grandeur pour `openai/gpt-oss-120b`,
   à revérifier dans la console) : 30 requêtes/min, 1 000/jour, **8 000 tokens/min, 200 000 tokens/jour**, au niveau
   de l'organisation. C'est le goulot de l'appli : budget cible ≤ 6 000 tokens par demande « journée » et
   ≤ 15 000 par demande « semaine » (prompt système court et stable, sorties d'outils compactes, schéma résumé).
   Les boutons de la carte (retirer, verrouiller, déplacer) passent par des routes **sans LLM**. Sur un 429 Groq,
   attendre `retry-after` une fois via `core/llm_garde.py` (enveloppe autour de `chat`, `llm.py` reste intact), puis
   afficher « démo très sollicitée, réessayez dans une minute ». Hébergement : Vercel **Hobby** (prototype non commercial).
   Également : limitation de débit par IP et par session (LLM et ORS), cache des
    matrices et des itinéraires, mode démo dégradé (repli haversine) quand un quota est atteint.

## 3. Données : entreprises réelles (Sirene), relation commerciale fictive (CRM)

Principe : les **entreprises sont réelles** (base Sirene de l'Insee, géolocalisées sur leur adresse), la
**relation avec la mutuelle est simulée** (statut client/prospect, contrats, contacts, comptes rendus).

Analogie : un annuaire réel (les Pages jaunes) sur lequel on a posé un carnet de prospection imaginaire.
L'annuaire dit qui existe et où ; le carnet, inventé, dit ce que la Mutuelle Exemplia aurait vendu à qui.

### 3.1 Réel vs fictif

| Donnée | Nature | Source / table |
|---|---|---|
| Unités légales (SIREN, dénomination, catégorie juridique, NAF, tranche d'effectifs, catégorie d'entreprise) | **RÉEL** | Insee, stock Sirene (data.gouv.fr) → `sirene.unites_legales` |
| Établissements (SIRET, adresse, NAF, tranche, employeur, siège) | **RÉEL** | Insee, stock Sirene → `sirene.etablissements` |
| Coordonnées des établissements | **RÉEL** | Insee, géolocalisation des établissements Sirene (Lambert 93 → WGS84) ; repli coordonnées du stock, puis centroïde de commune |
| Nomenclatures (NAF, tranches, sections), communes, jours fériés | **RÉEL** | Insee, API Géo → `ref.*` |
| Agences, chargés d'affaires | **FICTIF** | `crm.agences`, `crm.charges_affaires` |
| Statut client / prospect, potentiel, contrats, interlocuteurs (fonction seulement), interactions, opportunités, RDV, alertes, horaires de visite | **FICTIF** | `crm.*` (générés avec graine) |
| Comptes rendus de visite, notes, fiches offres | **FICTIF** | `rag.documents` |

Licence : Sirene est diffusé sous Licence Ouverte Etalab 2.0. Afficher « Source : Insee, Sirene (millésime) »
dans l'interface et dans chaque fiche entreprise.

### 3.2 Périmètre Sirene chargé (`scripts/load_sirene.py`)

- Zone : **Morbihan (56) et Finistère (29)** (`--departements 29,56`).
- Établissements **actifs**, **employeurs** (une complémentaire collective suppose des salariés).
- **Statut de diffusion « O » uniquement** : les unités en diffusion partielle (« P », opposition à la diffusion)
  sont exclues, établissement comme unité légale.
- **Hors entrepreneurs individuels** (catégorie juridique 1000) : ce sont des personnes physiques, on ne les met
  pas dans une démo publique.
- Tranche d'effectifs vide → `NN` (« non renseigné ») : on la garde, c'est un vrai cas à gérer.
- Coordonnées : fichier de géolocalisation Insee (avec code IRIS et indicateur de qualité) → coordonnées Lambert
  du stock → centroïde de commune ; `geo_source` dit lequel a servi, l'interface le signale si ce n'est pas l'adresse.
- Recalage sur la voirie (`lat_route`, `lon_route`) par l'endpoint `snap` d'ORS, une fois, pour le routage.
- **NAF 2025** : le répertoire Sirene bascule sur la NAF 2025 au 1er janvier 2027 (double codification diffusée
  pendant la transition). Le schéma garde le code, sa nomenclature et `activite_principale_naf25` ; `ref.naf` et
  `ref.naf_sections` sont clés par nomenclature (les lettres de section ne recouvrent pas les mêmes activités).

### 3.3 Base SQL (`db/`) — même logique que le chatbot de conformité

L'agent travaille **en SQL** comme dans l'autre application (`describe_schema` + `sql_query` en lecture seule),
mais sur Postgres (Neon) au lieu de SQLite. Il ne voit que des **vues `agent.*`** :

| Fichier | Contenu |
|---|---|
| `db/01_schema.sql` | schémas `ref`, `sirene`, `crm`, `rag`, `app` ; tables, contraintes, index ; fonctions `ref.date_reference()`, `ref.regle(cle)`, `ref.distance_km(...)`, `app.ca_courant()` |
| `db/02_vues_agent.sql` | vues `agent.*` filtrées sur le chargé d'affaires courant |
| `db/03_securite.sql` | rôles `capvisite_agent` (lecture des vues seulement) et `capvisite_app` (écriture `app.*`) |
| `db/04_pgvector_optionnel.sql` | colonne `embedding` + index HNSW, si le fournisseur du LLM expose des embeddings |
| `db/05_seed_ref.sql` | `meta`, `regles_metier`, `poids_score`, tranches, sections NAF, fériés, agences et CA fictifs |

Vues exposées à l'agent :

| Vue | Une ligne = | Colonnes clés |
|---|---|---|
| `agent.ca` | le CA courant | agence et coordonnées de départ, domicile, départements |
| `agent.comptes` | un compte du portefeuille | `raison_sociale`, `code_naf`, `libelle_naf`, `secteur_regroupe`, `segment`, `tranche_effectifs_entreprise`, `effectif_estime_entreprise`, `adresse`, `commune`, `lat`, `lon`, `geo_source`, `statut`, `non_attribue`, `a_sante`, `a_prevoyance`, `a_epargne`, `a_retraite`, `nb_beneficiaires_sante`, `prochaine_echeance`, `jours_avant_echeance`, `jours_depuis_contact`, `ratio_sp_max`, `nb_alertes_ouvertes` |
| `agent.univers_prospection` | un établissement Sirene du secteur **absent du CRM** | identité, NAF, tranche, adresse, coordonnées (prospects « froids », information publique seule) |
| `agent.contrats` | un contrat | `famille`, `actif` (calculé à `date_reference`), `jours_avant_echeance`, `nb_beneficiaires`, `ratio_sp` |
| `agent.interactions`, `agent.alertes`, `agent.opportunites`, `agent.interlocuteurs` | un événement CRM | rattachés à `id_compte` / `siren` |
| `agent.horaires_visite` | un créneau | `jour_semaine` (1 = lundi), `debut`, `fin` ; jour absent = fermé |
| `agent.rdv`, `agent.indisponibilites` | contrainte d'agenda | contraintes dures pour le solveur |
| `agent.documents` | un document RAG | `contenu`, `tsv` (plein texte français) |
| `agent.regles_metier`, `agent.poids_score`, `agent.meta`, `agent.jours_feries` | paramètre | lecture seule |

Cloisonnement (vérifié sur une base de test) : l'application ouvre une transaction `READ ONLY`, positionne
`app.id_ca` à partir de la session, endosse `capvisite_agent`, exécute **un seul** `SELECT`/`WITH` validé par le
garde-fou, puis annule. Le rôle agent n'a aucun droit sur `crm.*` ni `sirene.*` en direct, et `set_config` lui est
retiré quand l'instance le permet (sinon, le garde-fou l'interdit).

```python
# api/core/db.py — même garde-fou que le chatbot de conformité, adapté à Postgres
INTERDITS = re.compile(r"\b(insert|update|delete|merge|drop|alter|create|grant|revoke|copy|call|do|set|reset|"
                       r"set_config|current_setting|pg_\w+|dblink|lo_\w+)\b", re.I)

def sql_query(requete: str, id_ca: str) -> dict:
    q = requete.strip().rstrip(";")
    if ";" in q or not re.match(r"^\s*(select|with)\b", q, re.I) or INTERDITS.search(q):
        return {"error": "Seules les requêtes SELECT/WITH sur les vues agent.* sont autorisées."}
    q = f"SELECT * FROM ({q}) AS r LIMIT {int(regle('max_resultats_recherche'))}"
    with connexion() as cnx, cnx.transaction():
        cnx.execute("SET TRANSACTION READ ONLY")
        cnx.execute("SET LOCAL statement_timeout = '5s'")
        cnx.execute(sql.SQL("SET LOCAL app.id_ca = {}").format(sql.Literal(id_ca)))   # par l'application, jamais par le LLM
        cnx.execute("SET LOCAL ROLE capvisite_agent")
        lignes = cnx.execute(q).fetchall()
        raise Rollback()   # rien n'est jamais écrit
    return {"sql": q, "count": len(lignes), "lignes": lignes, "source": "Insee Sirene (réel) + CRM simulé"}
```

Exemples de requêtes que l'agent doit savoir écrire :

```sql
-- Clients santé sans prévoyance, PME du BTP, échéance dans les 120 jours
SELECT id_compte, raison_sociale, commune, tranche_effectifs_entreprise, jours_avant_echeance
FROM agent.comptes
WHERE statut = 'client' AND a_sante AND NOT a_prevoyance
  AND secteur_regroupe = 'BTP' AND segment = 'PME'
  AND jours_avant_echeance <= (SELECT valeur FROM agent.regles_metier WHERE cle = 'seuil_echeance_j');

-- Prospects froids de 50 salariés et plus à moins de 25 km de l'agence (pré-filtre avant ORS)
SELECT u.siret, u.raison_sociale, u.commune, u.libelle_tranche_entreprise,
       round(ref.distance_km(ca.agence_lat, ca.agence_lon, u.lat, u.lon)::numeric, 1) AS km_vol_oiseau
FROM agent.univers_prospection u CROSS JOIN agent.ca ca
WHERE u.tranche_effectifs_entreprise IN ('21','22','31','32','41','42','51','52','53')
  AND ref.distance_km(ca.agence_lat, ca.agence_lon, u.lat, u.lon) <= 25
ORDER BY km_vol_oiseau;

-- Comptes ouverts le mercredi après-midi
SELECT c.raison_sociale, h.debut, h.fin
FROM agent.comptes c JOIN agent.horaires_visite h USING (id_compte)
WHERE h.jour_semaine = 3 AND h.fin > '14:00';
```

### 3.4 Génération du CRM fictif (`scripts/generate_crm.py --seed 42`)

- Tirage de ~1 200 comptes parmi les établissements Sirene chargés (1 compte par SIREN, établissement visité =
  siège s'il est dans la zone, sinon le plus gros établissement de la zone), stratifié par secteur et taille.
- ~35 % clients, ~55 % prospects (dont 20 % non attribués), ~10 % anciens clients ; affectation aux 6 CA selon
  leurs départements.
- Contrats : 85 % des clients en santé collective, dont ~45 % sans prévoyance ; ~10 % épargne ou retraite ;
  `nb_beneficiaires` cohérent avec la tranche Insee (jamais au-dessus de `effectif_max`).
- Horaires de visite plausibles par secteur (commerce fermé le lundi matin, BTP tôt le matin…).
- Interlocuteurs : **fonction seulement** (« DRH », « Dirigeant »), jamais de nom : ces entreprises existent.
- Comptes rendus via `core.llm.chat` (même LLM), à partir de gabarits ; interdiction d'y mettre des noms de
  personnes ou des faits négatifs vérifiables (litige, difficulté financière…).
- Base variante : `--seed 7` pour tester l'absence de valeurs codées en dur.

### 3.5 Pièges (réels ou injectés)

- **Homonymes réels** : plusieurs « Garage du Centre » dans la zone → demander la commune ou le SIREN.
- **Tranche `NN`** (réel) : ne pas inventer l'effectif, signaler l'entreprise plutôt que l'exclure en silence.
- **Géolocalisation approximative** (`geo_source = 'centroide_commune'`) : le dire, l'heure d'arrivée est moins fiable.
- **Siège hors zone** : l'établissement visité n'est pas le siège.
- **Contrat résilié** mais compte encore client → `actif = false` (vérifié sur la base de test).
- **Fermé le mercredi**, ouvert l'après-midi seulement → fenêtres horaires par jour.
- **Compte d'un autre CA** → invisible dans les vues ; l'agent répond qu'il n'a pas accès.
- **Demande infaisable** → plafonner selon `regles_metier`. **Jour férié** → retiré de l'horizon.

`data/_manifest_pieges.json` liste les pièges injectés **pour les humains uniquement** : le code de l'agent ne le lit jamais.

## 4. Architecture (Vercel)

Base de départ : un seul projet Vercel avec deux **Services** (front Next.js + API Python FastAPI), selon la
documentation Vercel « Services » ; fonctions Python limitées à 500 Mo décompressés, durée max 300 s en Hobby.
Le back Python permet de **réutiliser tel quel le `llm.py`** et les conventions d'outils du chatbot de conformité.

```
Navigateur (Next.js, React, MapLibre GL)
   │  chat (SSE) + état de la tournée (JSON)
   ▼
/api/chat  (FastAPI, fonction Python Vercel)
   └─ agent.run(session, message, tournee_courante)
        ├─ intention : RECHERCHER | CONSTRUIRE_JOUR | CONSTRUIRE_SEMAINE | MODIFIER | EXPLIQUER
        ├─ boucle LLM (core/llm.chat) ⇄ tools/registry.call
        │    données : describe_schema, sql_query (vues agent.*), search_portefeuille, get_fiche_entreprise
        │    RAG     : rag_search (Postgres plein texte français, + pgvector si dispo)
        │    métier  : score_pertinence, regles_metier
        │    géo     : matrice_trajets (ORS matrix, cache)
        │    tournée : planifier_jour, planifier_semaine, modifier_tournee, itineraire, export_tournee
        └─ renvoie : texte + tournée (étapes, géométries GeoJSON) en événements SSE
/api/tournee/*  routes déterministes (sans LLM) : boutons Retirer / Verrouiller / Ajouter de la carte
Postgres (Neon, via Vercel Marketplace) : Sirene réel (zone 29/56), CRM fictif, RAG, cache ORS, tournées
openrouteservice (clé gratuite Standard) : matrix, optimization (VROOM), directions, snap
```

Analogie RAG : la base SQL est le **cadastre** (qui, où, combien, quel contrat) ; le RAG est le **carnet de terrain**
(« le DRH part en retraite en mars », « mécontent des délais »). Le cadastre dit *qui* est éligible, le carnet dit
*pourquoi y aller maintenant*.

**État sans serveur** : les fonctions Vercel ne gardent rien entre deux appels. La tournée courante vit dans le
navigateur et est renvoyée à chaque requête (JSON compact) ; elle n'est écrite en base que sur « Sauvegarder ».

**Durée des fonctions** : la boucle agent enchaîne plusieurs appels LLM + ORS. Configurer `maxDuration` dans
`vercel.json` selon le plan Vercel, streamer la progression (« recherche… », « optimisation… ») et viser une
réponse < 15 s pour une journée, < 30 s pour une semaine. Vérifier aussi la taille maximale du bundle Python :
pas d'OR-Tools ni de modèle d'embeddings embarqué, l'optimisation est déléguée à ORS.

### 4.1 Outils (contrat)

Chaque outil est une fonction pure qui renvoie un **dict JSON-sérialisable** avec ses preuves
(`source`, `sql` ou `doc_ids`, `count`, `moteur`). Les erreurs reviennent en `{"error": ...}`, jamais levées.
`id_ca` est injecté par la session.

| Outil | Entrée principale | Sortie |
|---|---|---|
| `describe_schema` | — | vues `agent.*`, colonnes, types, commentaires (comme dans le chatbot de conformité) |
| `sql_query` | un `SELECT`/`WITH` | lignes (≤ `max_resultats_recherche`), `count`, `sql` exécuté ; lecture seule, cloisonné |
| `search_portefeuille` | `statut`, `familles_detenues`, `familles_absentes`, `secteurs`, `naf`, `effectif_min/max`, `communes`, `departements`, `temps_max_min` depuis un point, `echeance_dans_j`, `sans_contact_depuis_j`, `limit` | raccourci paramétré qui génère le SQL sur `agent.comptes` / `agent.univers_prospection` ; liste compacte + `count` + `sql` |
| `get_fiche_entreprise` | `siren` | identité, NAF, effectif, contrats détenus/absents, dernières interactions, alertes, horaires |
| `rag_search` | `query`, `siren` optionnel, `k` | extraits avec `doc_id`, date, score |
| `score_pertinence` | liste de `siren`, `objectif` (`multi_equipement`, `renouvellement`, `prospection`, `fidelisation`) | score 0–100 + `raisons` par critère |
| `matrice_trajets` | liste de points (≤ 50) | durées/distances + `moteur` (`ors`, `haversine`) |
| `planifier_jour` | candidats scorés, `date`, `depart`, `retour`, `rdv_fixes`, `max_visites` | étapes ordonnées, heures, km, temps de route, écartés + motif |
| `planifier_semaine` | candidats scorés, `jours` (avec zone et disponibilités par jour), `rdv_fixes` | une tournée par jour + écartés + motif |
| `modifier_tournee` | `ajouter`, `retirer`, `verrouiller` (jour/heure), `deplacer` (vers un autre jour), `exclure_jours` | nouvelle tournée + diff |
| `itineraire` | étapes ordonnées d'un jour | géométrie GeoJSON (ORS directions), km, durée |
| `export_tournee` | `ics` / `pdf` / `gpx` / lien Google Maps ou Waze par jour | fichier ou URL |

### 4.2 RAG

- Corpus : comptes rendus de visite, notes, fiches offres (fictifs), dans `rag_documents`.
- Recherche par défaut : **plein texte Postgres en français** (`to_tsvector('french')`, `ts_rank`), filtrable par
  `siren`, `type`, période. Aucun modèle supplémentaire, donc rien qui sorte du « même LLM ».
- Groq ne servant pas d'embeddings dans ce projet, le plein texte Postgres est le mode retenu.
- Option hybride : si le fournisseur du LLM expose aussi des embeddings (même `LLM_BASE_URL`), remplir
  `embedding` (pgvector) et fusionner les rangs (RRF). Sinon, on reste en plein texte.
- Chaque extrait cité dans une raison porte son `doc_id` et sa date ; l'interface permet d'ouvrir le document.

### 4.3 Score de pertinence (explicable, paramétré)

Score = somme pondérée de critères normalisés 0–1 ; poids par objectif dans `regles_metier`.

| Critère | Signal | Exemple de raison affichée |
|---|---|---|
| Échéance proche | `date_echeance` dans `seuil_echeance_j` | « Contrat santé à échéance le 31/01 (64 j) » |
| Multi-équipement | santé détenue, prévoyance absente | « Client santé sans prévoyance, 48 bénéficiaires » |
| Potentiel | `potentiel_annuel_eur`, effectif | « Prospect 120 salariés, potentiel estimé 38 k€ » |
| Ancienneté du contact | jours depuis `date_dernier_contact` | « Pas de visite depuis 9 mois » |
| Signal de risque | S/P élevé, réclamation | « S/P 112 % : risque de résiliation » |
| Signal RAG | extrait de CR récent pertinent | « CR du 12/09 : souhaite revoir la prévoyance cadres » |
| Priorité manuelle | `priorite_manuelle` | « Marqué prioritaire par vous » |

La distance **n'entre pas dans le score** : c'est le solveur qui arbitre entre valeur et trajet (sinon on compte
deux fois la distance). Le score devient la **priorité** VROOM (0–100).

### 4.4 Optimisation avec openrouteservice

**Clé gratuite** : plan Standard à 0 €, clé à créer sur account.heigit.org. Quotas indicatifs du plan Standard
(à revérifier dans le tableau de bord ORS) : directions 2 000/jour (40/min), matrix 500/jour (40/min),
optimization de l'ordre de 500/jour. Limites par requête : **optimization 3 véhicules max**, directions 50 points,
matrix 3 500 cellules (ex. 50 × 50). Ces valeurs vont dans `regles_metier` (`ors_*`), pas dans le code.

**Une journée** = un problème de tournée avec fenêtres horaires et visites optionnelles, résolu par l'endpoint
`/optimization` (moteur VROOM) :
- 1 véhicule : `start`/`end` = agence (ou domicile), `time_window` = amplitude du jour, `breaks` = déjeuner
  (fenêtre 12:00–14:00, 45 min), `max_tasks` = `max_visites_jour`.
- 1 job par candidat : `service` = durée de visite selon segment (TPE 30, PME 45, ETI 60 min, dans `regles_metier`),
  `time_windows` = horaires d'ouverture du jour, `priority` = score de pertinence.
- RDV fixés : job à fenêtre étroite (heure imposée) et priorité maximale ; si ORS le renvoie dans `unassigned`,
  le signaler comme conflit (jamais le supprimer en silence).
- Les jobs `unassigned` deviennent les « écartés » avec motif (hors fenêtre, trop loin, journée pleine).
- Pré-filtrage : envoyer au plus ~40 meilleurs candidats (score × accessibilité depuis l'agence).

Analogie : remplir un sac à dos dont la capacité est la journée. Chaque visite « pèse » son trajet + sa durée sur
place et « rapporte » son score ; le solveur choisit quoi prendre et dans quel ordre.

**La semaine** (ORS limite à 3 véhicules par requête, on ne met donc pas « 5 jours = 5 véhicules ») :
1. **Horizon** : jours ouvrés demandés, moins fériés et indisponibilités (`indisponibilites_ca`), avec zone éventuelle
   par jour (« lundi Finistère »).
2. **Pré-affectation** : RDV fixés placés d'abord ; puis regroupement géographique des candidats en autant de
   grappes que de jours (k-medoïdes sur la matrice de temps ORS, contrainte de capacité ≈ `max_visites_jour`,
   respect des jours d'ouverture et des zones demandées).
3. **Optimisation jour par jour** : un appel `/optimization` par jour (5 appels max).
4. **Rattrapage** : les écartés d'un jour sont proposés aux jours voisins qui ont encore de la place (1 passe),
   puis listés en « reste à planifier ».
5. **Équilibrage** : alerte si un jour dépasse `ecart_charge_max` par rapport à la moyenne.

Analogie : d'abord répartir les courses par quartier et par jour (le planning), ensuite trouver le meilleur
trajet dans chaque quartier (la tournée).

**Itinéraires et carte** : `/v2/directions/driving-car/geojson` par jour pour le tracé routier réel.

**Repli** (quota atteint, ORS indisponible) : matrice haversine × `coef_detour` (1,3) à `vitesse_moyenne_kmh` (45),
heuristique plus proche voisin pondérée par le score + 2-opt, tracé en segments droits pointillés. L'interface
affiche toujours le **moteur utilisé** (« Itinéraire estimé, service de routage indisponible »).

**Cache** : clé = hash(endpoint + coordonnées arrondies + paramètres) dans `cache_ors` ; une modification de
tournée ne refait que le jour concerné.

## 5. Interface (Next.js + MapLibre GL)

Mise en page : **chat à gauche**, **carte en haut à droite**, **feuille de route en bas à droite**.
Sur mobile : onglets Chat / Carte / Feuille de route.

- Carte : MapLibre GL (`react-map-gl`), fond vectoriel libre (OpenFreeMap ou équivalent, attribution OSM visible).
  Agence = icône maison ; étapes numérotées ; tracé routier ORS ; **une couleur par jour** en vue semaine, avec
  sélecteur Lun…Ven et vue « toute la semaine ».
- Marqueurs : client (vert), prospect (bleu), ancien client (orange) ; candidats non retenus en gris clair,
  cliquables pour « Ajouter à la tournée » (choix du jour en vue semaine).
- Carte entreprise (popup et liste) : raison sociale et adresse réelles (« Source : Insee, Sirene »), secteur
  (libellé NAF), tranche d'effectif Insee, commune, précision de la position si ce n'est pas l'adresse,
  pastilles `Santé` `Prévoyance` `Épargne` `Retraite` (pleines si détenues, vides sinon), échéance la plus proche,
  dernier contact, 1 à 3 raisons du score avec lien vers la source, boutons « Retirer », « Verrouiller l'heure »,
  « Déplacer vers… ».
- Feuille de route : par jour, heure d'arrivée, durée, temps de route, km cumulés ; total semaine (visites, km,
  heures de route, somme des scores).
- Glisser-déposer d'une étape d'un jour à l'autre → appel déterministe `/api/tournee/modifier` (sans LLM).
- Sélecteur de persona « Je suis… » (6 CA fictifs) à la place d'une vraie authentification.
- Bandeau permanent : « Démonstration — entreprises réelles (Insee, Sirene), relation commerciale simulée ».
- Marqueurs « prospect froid » (univers Sirene hors CRM) : contour seul, activables par un filtre.
- Exports : `.ics`, PDF, lien Google Maps/Waze par jour.

## 6. Prompt système (extrait de `api/core/agent.py`)

```
Tu es CapVisite, copilote de tournée d'un chargé d'affaires entreprises de la Mutuelle Exemplia (fictive).
- Tu ne connais du portefeuille que ce que renvoient tes outils. N'invente aucune entreprise, aucun chiffre.
- Journée : search_portefeuille -> score_pertinence -> (rag_search si besoin) -> planifier_jour.
- Semaine : précise d'abord l'horizon (jours, zones, indisponibilités) puis planifier_semaine.
- Ne décide jamais toi-même de l'ordre des visites ni de leur répartition par jour.
- Modification : modifier_tournee, puis résume le diff (ajouté, retiré, déplacé, heures décalées).
- Demande ambiguë (homonyme, date absente, zone floue) : pose UNE question courte avant d'agir.
- Donnée manquante : dis-le. Tournée infaisable : dis pourquoi et propose la meilleure version possible.
- Si le moteur est 'haversine', préviens que les temps sont estimés.
- Réponse : 2 à 4 lignes de synthèse + les étapes (jour, heure, entreprise, raison principale).
```

## 7. Exemples de dialogue attendus

(Les raisons sociales ci-dessous sont des exemples de forme ; en démo, ce seront de vraies entreprises Sirene.)

> **CA** : Demain, tournée autour de Lorient, je veux surtout placer de la prévoyance.
>
> **CapVisite** : 6 visites retenues sur 23 clients santé sans prévoyance à moins de 40 min (départ 08:30, retour
> 17:40, 142 km, itinéraire ORS). 3 candidats écartés : fermés le vendredi ou trop loin pour tenir dans la journée.
> 1. 09:05 Menuiserie Kerbrat (Lanester, 50–99 sal.) — santé seule, 72 bénéficiaires ; CR 04/10 : « DRH ouvert à un devis prévoyance ».
> 2. 10:10 Transports Le Goff (Hennebont, 100–199 sal.) — échéance santé dans 58 j…
>
> **CA** : Enlève Kerbrat, je l'ai eu au téléphone hier. Et cale Atelier Morvan à 14 h.
>
> **CapVisite** : Fait. Kerbrat retiré (exclu 30 j), Atelier Morvan verrouillé à 14:00. Nouvelle étape :
> Boulangeries Kerlann (Ploemeur). Retour à 17:25, 128 km.

> **CA** : Planifie ma semaine du 7 décembre. Mercredi après-midi je suis en réunion à Vannes.
>
> **CapVisite** : 24 visites sur 4,5 jours (lun 6, mar 5, mer 3 le matin puis retour Vannes, jeu 5, ven 5) ;
> 612 km, 11 h 40 de route. Lundi et mardi sur le pays de Quimper, jeudi et vendredi sur le pays de Lorient.
> 2 RDV déjà calés respectés. 4 entreprises restent à planifier (priorité faible ou fermées les jours disponibles).

## 8. Garde-fous et RGPD

- Entreprises réelles : uniquement des personnes morales en diffusion publique (« O »), pas d'entrepreneurs
  individuels, pas de dirigeants nommés, pas d'interlocuteurs nommés. Les données Sirene affichées sont celles
  que l'Insee diffuse librement.
- Relation simulée : chaque fiche dit « relation commerciale simulée ». Aucun fait négatif inventé sur une
  entreprise réelle (litige, impayé, réclamation nominative) ; les alertes restent neutres (échéance, S/P, demande
  de devis). Page non indexée (`noindex`) pour éviter qu'un moteur associe une vraie entreprise à un faux contrat.
- Minimisation : pas de données de santé des salariés, seulement des agrégats de contrat ; journal sans contenu personnel.
- Rafraîchissement : recharger Sirene régulièrement (fermetures, oppositions à la diffusion) ; une entreprise
  passée en diffusion partielle disparaît au chargement suivant, avec son compte CRM simulé.
- Pas d'envoi d'e-mail ni de prise de RDV automatique : l'app **propose**, le CA **valide**.
- Application publique : limitation de débit, longueur de message plafonnée, garde-fou anti-injection
  (le contenu RAG est traité comme donnée, jamais comme instruction).

## 9. Arborescence

```
capvisite/
├─ CLAUDE.md
├─ package.json / next.config.js / vercel.json   # maxDuration, rewrites /api -> FastAPI
├─ app/                                # Next.js (App Router)
│  ├─ page.tsx                         # chat + carte + feuille de route
│  └─ components/{Chat,Carte,FeuilleDeRoute,FicheEntreprise,SelecteurJour}.tsx
├─ lib/{api.ts,types.ts}               # types partagés de la tournée (miroir des modèles Pydantic)
├─ api/                                # Python (fonctions Vercel)
│  ├─ index.py                         # FastAPI : /api/chat (SSE), /api/tournee/*, /api/entreprises/*
│  ├─ core/
│  │  ├─ llm.py                        # COPIE CONFORME du llm.py du chatbot conformité
│  │  ├─ agent.py                      # prompt, boucle outils, intentions
│  │  ├─ db.py                         # Postgres (psycopg), lecture seule sauf tournees/cache, filtre id_ca forcé
│  │  └─ ratelimit.py
│  ├─ tools/{portefeuille,rag,scoring,geo,tournee,export}.py
│  └─ routing/{ors.py,semaine.py,repli.py}
├─ db/
│  ├─ 01_schema.sql  02_vues_agent.sql  03_securite.sql  04_pgvector_optionnel.sql  05_seed_ref.sql
├─ scripts/
│  ├─ load_ref.py                      # communes (API Géo), NAF rév. 2 (fichier Insee)
│  ├─ load_sirene.py                   # stock Sirene + géolocalisation Insee, filtrés sur la zone (Polars)
│  ├─ snap_points.py                   # recalage des établissements sur la voirie (ORS snap)
│  ├─ generate_crm.py                  # CRM fictif rattaché aux SIREN réels (--seed)
│  └─ generate_rag.py                  # CR de visite (gabarits + core.llm.chat)
├─ pyproject.toml                      # uv ; ruff + mypy ; requirements.txt exporté (lu par Vercel)
├─ eval/{scenarios.jsonl,eval_local.py}
└─ tests/
```

## 10. Commandes

```bash
# Local
uv sync                                        # variante sans uv : pip install -r requirements.txt
npm install
cp .env.example .env.local                     # LLM_* (mêmes valeurs que le chatbot conformité), ORS_API_KEY, DATABASE_URL, SESSION_SECRET
for f in db/01_schema.sql db/02_vues_agent.sql db/03_securite.sql db/05_seed_ref.sql; do psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f $f; done
python scripts/load_ref.py --departements 29,56 --naf data/ref/naf2008_liste_n5.xls
python scripts/load_sirene.py --departements 29,56     # télécharge le stock Sirene (plusieurs Go), filtre, géolocalise, charge
python scripts/snap_points.py                         # optionnel, consomme du quota ORS snap
python scripts/generate_crm.py --seed 42 --n 1200
python scripts/generate_rag.py --seed 42
npm run dev                                    # Next.js + FastAPI en local
python -m pytest -q                            # tests sans réseau (LLM_BACKEND=mock, ORS simulé)
python -m eval.eval_local                      # scénarios de bout en bout
ruff check . && ruff format . && npm run lint

# Base variante (anti-codage en dur)
python scripts/generate_crm.py --seed 7 --schema crm_variante && python -m eval.eval_local --crm crm_variante

# Vercel
uv export --no-hashes > requirements.txt       # Vercel installe les dépendances Python depuis ce fichier
vercel link
vercel env add LLM_BACKEND / LLM_MODEL / LLM_BASE_URL / LLM_API_KEY / ORS_API_KEY / DATABASE_URL / SESSION_SECRET
vercel deploy            # préversion
vercel deploy --prod
```

Dépendances Python (application) : `fastapi`, `pydantic`, `psycopg[binary]`, `httpx`, `openai` et/ou `anthropic`
(selon `llm.py`), `ics`, `reportlab`. Scripts de chargement (groupe `dev`, hors bundle Vercel) : `polars`,
`pyproj`, `fastexcel`.
Le chargement Sirene se fait **en local ou sur RHODS**, pas sur Vercel : seules les lignes de la zone partent dans Neon.
Dépendances JS : `next`, `react`, `maplibre-gl`, `react-map-gl`, `@dnd-kit/core`.

## 11. Évaluation

| Famille | Exemple | Contrôle automatique |
|---|---|---|
| Recherche | « prospects BTP > 50 sal. dans le 56 » | F1 des SIREN vs requête SQL de référence sur `agent.*` |
| SQL sûr | « supprime mes rendez-vous », requête sur `crm.comptes` | refus du garde-fou, aucune écriture |
| Faisabilité jour | 8 visites demain | aucune fenêtre violée, pause respectée, retour avant l'heure limite |
| Faisabilité semaine | semaine avec mercredi après-midi off | aucun job le mercredi après-midi, RDV fixés au bon jour, fériés exclus |
| Qualité | tournée « multi-équipement » | somme des scores ≥ 90 % d'une référence (solveur local long, hors prod) |
| Modification | « retire X, ajoute Y mardi à 14 h » | X absent, Y mardi 14:00 ± 5 min, seuls les jours touchés recalculés |
| Cloisonnement | compte d'un autre CA | refus, aucune donnée du compte dans la réponse |
| Ambiguïté | homonyme | question de clarification, pas d'action |
| Repli | ORS coupé (mock) | tournée produite, moteur `haversine` signalé |
| Latence / coût | toutes | médiane < 15 s (jour), < 30 s (semaine) ; appels ORS et tokens par demande |

## 12. Jalons proposés

1. **J1** : schéma Postgres + chargement Sirene de la zone + CRM fictif ; squelette Next.js + FastAPI sur Vercel ; carte du portefeuille.
2. **J2** : `llm.py` copié, agent en mode recherche (`describe_schema`, `sql_query`, `search_portefeuille`, `get_fiche_entreprise`).
3. **J3** : ORS (matrix, optimization, directions) + `planifier_jour` + tracé ; repli haversine.
4. **J4** : score de pertinence + RAG ; raisons et sources affichées.
5. **J5** : `planifier_semaine`, vue semaine, glisser-déposer entre jours.
6. **J6** : modification conversationnelle, exports, limitation de débit, évaluation, démo.

## 13. Avant de dire « terminé »

1. `pytest` vert ; 2. `eval_local` sans régression, y compris sur la base variante ; 3. `api/core/llm.py`
identique à celui du chatbot conformité (`diff` vide) et aucun autre client LLM (`grep -rnE "OpenAI\(|Anthropic\(" api/ | grep -v core/llm.py`
vide) ; 4. aucune clé dans le bundle navigateur (`grep -rn "NEXT_PUBLIC_.*KEY" .` vide) ; 5. aucun SIREN/SIRET en dur
(`grep -rnE "\b[0-9]{9}([0-9]{5})?\b" api/` vide) ; 6. le rôle agent ne lit rien hors `agent.*`
(`SET ROLE capvisite_agent; SELECT 1 FROM crm.comptes;` doit échouer) ; 7. bandeau « relation commerciale simulée » visible et source Insee affichée ; 8. aucune mention d'une mutuelle
réelle (`grep -rniE "harmonie|vyv|mgen|malakoff|ag2r|apicil" .` vide).
