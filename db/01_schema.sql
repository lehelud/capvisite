-- =====================================================================================
-- CapVisite — schéma Postgres (Neon / Vercel Postgres, PostgreSQL >= 15)
--
-- Quatre schémas, une règle simple :
--   ref     référentiels et paramètres (nomenclatures réelles + règles métier)
--   sirene  données RÉELLES issues de la base Sirene de l'Insee (Licence Ouverte Etalab 2.0)
--   crm     données FICTIVES (relation commerciale simulée avec la « Mutuelle Exemplia »)
--   rag     documents FICTIFS indexés (comptes rendus, notes, fiches offres)
--   app     état applicatif (tournées sauvegardées, cache openrouteservice, journal)
--
-- L'agent n'interroge que les vues v_* (lecture seule, filtrées par chargé d'affaires via RLS).
-- =====================================================================================

CREATE SCHEMA IF NOT EXISTS ref;
CREATE SCHEMA IF NOT EXISTS sirene;
CREATE SCHEMA IF NOT EXISTS crm;
CREATE SCHEMA IF NOT EXISTS rag;
CREATE SCHEMA IF NOT EXISTS app;

-- -------------------------------------------------------------------------------------
-- REF : paramètres et nomenclatures
-- -------------------------------------------------------------------------------------

CREATE TABLE ref.meta (
    cle    TEXT PRIMARY KEY,           -- date_reference, graine_crm, millesime_sirene, version_schema
    valeur TEXT NOT NULL
);
COMMENT ON TABLE ref.meta IS 'Métadonnées. date_reference = « aujourd''hui » pour toute l''application (jamais CURRENT_DATE).';

CREATE TABLE ref.regles_metier (
    cle         TEXT PRIMARY KEY,
    valeur      NUMERIC NOT NULL,
    unite       TEXT,
    description TEXT NOT NULL
);
COMMENT ON TABLE ref.regles_metier IS 'Tous les seuils et paramètres. Aucun seuil codé en dur dans le code.';

CREATE TABLE ref.poids_score (
    objectif TEXT NOT NULL,            -- multi_equipement, renouvellement, prospection, fidelisation
    critere  TEXT NOT NULL,            -- echeance, multi_equipement, potentiel, anciennete_contact, risque, signal_rag, priorite_manuelle
    poids    NUMERIC NOT NULL CHECK (poids >= 0),
    PRIMARY KEY (objectif, critere)
);

-- NAF rév. 2 et NAF 2025 coexistent pendant la transition (les lettres de section ne désignent pas
-- les mêmes activités d'une nomenclature à l'autre) : la clé inclut donc la nomenclature.
CREATE TABLE ref.naf_sections (
    nomenclature     TEXT NOT NULL CHECK (nomenclature IN ('NAFRev2','NAF2025')),
    section          CHAR(1) NOT NULL,
    libelle          TEXT NOT NULL,
    secteur_regroupe TEXT NOT NULL,         -- regroupement lisible pour le chargé d'affaires
    PRIMARY KEY (nomenclature, section)
);

CREATE TABLE ref.naf (
    nomenclature TEXT NOT NULL CHECK (nomenclature IN ('NAFRev2','NAF2025')),
    code         TEXT NOT NULL,             -- sous-classe, format Sirene '43.21A'
    libelle      TEXT NOT NULL,
    section      CHAR(1) NOT NULL,
    division     TEXT,                      -- 2 premiers chiffres
    PRIMARY KEY (nomenclature, code),
    FOREIGN KEY (nomenclature, section) REFERENCES ref.naf_sections(nomenclature, section)
);

CREATE TABLE ref.tranches_effectifs (
    code            TEXT PRIMARY KEY,       -- codes Insee : NN, 00, 01, 02, 03, 11, 12, 21, 22, 31, 32, 41, 42, 51, 52, 53
    libelle         TEXT NOT NULL,
    effectif_min    INTEGER,
    effectif_max    INTEGER,
    effectif_estime INTEGER,                -- valeur centrale utilisée quand on a besoin d'un nombre (toujours signalée « estimé »)
    segment         TEXT                    -- TPE, PME, ETI, GE
);

CREATE TABLE ref.categories_juridiques (
    code    TEXT PRIMARY KEY,               -- niveau III (4 caractères), ex. 5499, 5710
    libelle TEXT NOT NULL
);

CREATE TABLE ref.communes (
    code_insee   TEXT PRIMARY KEY,
    nom          TEXT NOT NULL,
    departement  TEXT NOT NULL,
    codes_postaux TEXT[],
    lat          DOUBLE PRECISION,
    lon          DOUBLE PRECISION
);
CREATE INDEX ON ref.communes (departement);

CREATE TABLE ref.jours_feries (
    jour    DATE PRIMARY KEY,
    libelle TEXT NOT NULL
);

-- -------------------------------------------------------------------------------------
-- SIRENE : données réelles (Insee). Chargées par scripts/load_sirene.py.
-- Filtre de chargement : départements de la zone, établissements actifs, statut de diffusion « O »,
-- employeurs, hors entrepreneurs individuels (personnes physiques) — voir CLAUDE.md § 3.
-- -------------------------------------------------------------------------------------

CREATE TABLE sirene.unites_legales (
    siren                   CHAR(9) PRIMARY KEY,
    denomination            TEXT,
    sigle                   TEXT,
    denomination_usuelle    TEXT,
    categorie_juridique     TEXT,           -- libellé via ref.categories_juridiques (jointure externe)
    activite_principale     TEXT,           -- code NAF de l'unité légale
    nomenclature_activite   TEXT,
    tranche_effectifs       TEXT REFERENCES ref.tranches_effectifs(code),
    annee_effectifs         SMALLINT,
    categorie_entreprise    TEXT,           -- PME, ETI, GE (Insee)
    economie_sociale_solidaire BOOLEAN,
    societe_mission         BOOLEAN,
    date_creation           DATE,
    etat_administratif      CHAR(1),        -- A actif, C cessé
    nic_siege               CHAR(5),
    date_dernier_traitement TIMESTAMP,
    date_import             DATE NOT NULL
);

CREATE TABLE sirene.etablissements (
    siret                    CHAR(14) PRIMARY KEY,
    siren                    CHAR(9) NOT NULL REFERENCES sirene.unites_legales(siren),
    nic                      CHAR(5) NOT NULL,
    est_siege                BOOLEAN NOT NULL,
    enseigne                 TEXT,
    denomination_usuelle     TEXT,
    activite_principale      TEXT,          -- code NAF dans la nomenclature indiquée ci-dessous
    nomenclature_activite    TEXT,          -- 'NAFRev2' puis 'NAF2025' après le basculement du répertoire
    activite_principale_naf25 TEXT,         -- double codification diffusée pendant la transition
    tranche_effectifs        TEXT REFERENCES ref.tranches_effectifs(code),
    annee_effectifs          SMALLINT,
    caractere_employeur      CHAR(1),       -- O / N
    date_creation            DATE,
    etat_administratif       CHAR(1) NOT NULL,
    -- adresse
    numero_voie              TEXT,
    indice_repetition        TEXT,
    type_voie                TEXT,
    libelle_voie             TEXT,
    complement_adresse       TEXT,
    code_postal              TEXT,
    code_commune             TEXT,           -- jointure ref.communes
    libelle_commune          TEXT,
    departement              TEXT GENERATED ALWAYS AS (
                               CASE WHEN code_commune LIKE '97%' THEN left(code_commune, 3)
                                    ELSE left(code_commune, 2) END) STORED,
    adresse                  TEXT GENERATED ALWAYS AS (
                               btrim(regexp_replace(coalesce(numero_voie, '') || ' ' || coalesce(indice_repetition, '') || ' ' ||
                                 coalesce(type_voie, '') || ' ' || coalesce(libelle_voie, ''), '\s+', ' ', 'g'))) STORED,
    -- géolocalisation
    x_l93                    DOUBLE PRECISION,   -- Lambert 93 (EPSG:2154) tel que diffusé par l'Insee
    y_l93                    DOUBLE PRECISION,
    lat                      DOUBLE PRECISION,   -- WGS84, calculé au chargement
    lon                      DOUBLE PRECISION,
    geo_source               TEXT CHECK (geo_source IN ('insee_geoloc','insee_stock','ban','centroide_commune')),
    geo_qualite              TEXT,               -- indicateur de qualité du fichier de géolocalisation Insee
    code_iris                TEXT,
    lat_route                DOUBLE PRECISION,   -- point recalé sur la voirie (ORS snap), pour le routage
    lon_route                DOUBLE PRECISION,
    date_import              DATE NOT NULL
);
CREATE INDEX ON sirene.etablissements (siren);
CREATE INDEX ON sirene.etablissements (departement);
CREATE INDEX ON sirene.etablissements (code_commune);
CREATE INDEX ON sirene.etablissements (activite_principale);
CREATE INDEX ON sirene.etablissements (tranche_effectifs);
COMMENT ON TABLE sirene.etablissements IS 'Données réelles Insee (Sirene + géolocalisation). Source à afficher : « Insee, Sirene, <millésime> ».';

-- -------------------------------------------------------------------------------------
-- CRM : données FICTIVES. Générées par scripts/generate_crm.py (graine).
-- Rattachées à de vraies entreprises Sirene : la relation commerciale, elle, est simulée.
-- -------------------------------------------------------------------------------------

CREATE TABLE crm.agences (
    id_agence   TEXT PRIMARY KEY,
    nom         TEXT NOT NULL,
    code_commune TEXT,
    adresse     TEXT,
    lat         DOUBLE PRECISION NOT NULL,
    lon         DOUBLE PRECISION NOT NULL
);

CREATE TABLE crm.charges_affaires (
    id_ca        TEXT PRIMARY KEY,
    prenom       TEXT NOT NULL,            -- fictif
    nom          TEXT NOT NULL,            -- fictif
    id_agence    TEXT NOT NULL REFERENCES crm.agences(id_agence),
    departements TEXT[] NOT NULL,          -- secteur géographique, ex. '{56}'
    lat_domicile DOUBLE PRECISION,         -- départ possible depuis le domicile (fictif)
    lon_domicile DOUBLE PRECISION
);

CREATE TABLE crm.comptes (
    id_compte            TEXT PRIMARY KEY,
    siren                CHAR(9) NOT NULL REFERENCES sirene.unites_legales(siren),
    siret_visite         CHAR(14) NOT NULL REFERENCES sirene.etablissements(siret),  -- établissement où l'on se rend
    id_ca                TEXT REFERENCES crm.charges_affaires(id_ca),               -- NULL = prospect non attribué
    statut               TEXT NOT NULL CHECK (statut IN ('client','prospect','ancien_client')),
    potentiel_annuel_eur NUMERIC(12,2),
    date_entree_crm      DATE NOT NULL,
    date_dernier_contact DATE,
    priorite_manuelle    SMALLINT CHECK (priorite_manuelle BETWEEN 1 AND 3),
    UNIQUE (siren)
);
CREATE INDEX ON crm.comptes (id_ca);
CREATE INDEX ON crm.comptes (statut);

CREATE TABLE crm.interlocuteurs (
    id_interlocuteur TEXT PRIMARY KEY,
    id_compte        TEXT NOT NULL REFERENCES crm.comptes(id_compte) ON DELETE CASCADE,
    fonction         TEXT NOT NULL,        -- 'DRH', 'Dirigeant', 'DAF', 'Responsable paie'... (pas de nom : entreprises réelles)
    decideur         BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE crm.contrats (
    id_contrat              TEXT PRIMARY KEY,
    id_compte               TEXT NOT NULL REFERENCES crm.comptes(id_compte) ON DELETE CASCADE,
    famille                 TEXT NOT NULL CHECK (famille IN ('sante_collective','prevoyance_collective','epargne_salariale','retraite_collective')),
    offre                   TEXT NOT NULL, -- nom d'offre fictif
    college                 TEXT CHECK (college IN ('ensemble','cadres','non_cadres')),
    date_effet              DATE NOT NULL,
    date_echeance           DATE NOT NULL,
    date_resiliation        DATE,
    nb_beneficiaires        INTEGER CHECK (nb_beneficiaires >= 0),
    cotisation_annuelle_eur NUMERIC(12,2),
    ratio_sp                NUMERIC(6,3),  -- sinistres / primes
    CHECK (date_echeance >= date_effet),
    CHECK (date_resiliation IS NULL OR date_resiliation >= date_effet)
);
CREATE INDEX ON crm.contrats (id_compte);
CREATE INDEX ON crm.contrats (famille, date_echeance);

CREATE TABLE crm.horaires_visite (
    id_compte   TEXT NOT NULL REFERENCES crm.comptes(id_compte) ON DELETE CASCADE,
    jour_semaine SMALLINT NOT NULL CHECK (jour_semaine BETWEEN 1 AND 7),   -- ISO : 1 = lundi
    debut       TIME NOT NULL,
    fin         TIME NOT NULL,
    CHECK (fin > debut),
    PRIMARY KEY (id_compte, jour_semaine, debut)
);
COMMENT ON TABLE crm.horaires_visite IS 'Créneaux où une visite est possible (fictifs). Un jour absent = fermé ce jour-là.';

CREATE TABLE crm.interactions (
    id_interaction TEXT PRIMARY KEY,
    id_compte      TEXT NOT NULL REFERENCES crm.comptes(id_compte) ON DELETE CASCADE,
    id_ca          TEXT REFERENCES crm.charges_affaires(id_ca),
    date           DATE NOT NULL,
    canal          TEXT NOT NULL CHECK (canal IN ('visite','telephone','email','visio','salon')),
    objet          TEXT NOT NULL,
    doc_id         TEXT                    -- compte rendu dans rag.documents
);
CREATE INDEX ON crm.interactions (id_compte, date DESC);

CREATE TABLE crm.opportunites (
    id_opportunite     TEXT PRIMARY KEY,
    id_compte          TEXT NOT NULL REFERENCES crm.comptes(id_compte) ON DELETE CASCADE,
    famille            TEXT NOT NULL CHECK (famille IN ('sante_collective','prevoyance_collective','epargne_salariale','retraite_collective')),
    etape              TEXT NOT NULL CHECK (etape IN ('detection','qualification','proposition','negociation','gagnee','perdue')),
    montant_estime_eur NUMERIC(12,2),
    date_cible         DATE
);

CREATE TABLE crm.rdv (
    id_rdv    TEXT PRIMARY KEY,
    id_compte TEXT NOT NULL REFERENCES crm.comptes(id_compte) ON DELETE CASCADE,
    id_ca     TEXT NOT NULL REFERENCES crm.charges_affaires(id_ca),
    debut     TIMESTAMP NOT NULL,          -- heure locale (Europe/Paris)
    fin       TIMESTAMP NOT NULL,
    statut    TEXT NOT NULL CHECK (statut IN ('confirme','a_confirmer','annule')),
    CHECK (fin > debut)
);
COMMENT ON TABLE crm.rdv IS 'RDV déjà calés : contraintes dures pour le solveur.';

CREATE TABLE crm.alertes (
    id_alerte TEXT PRIMARY KEY,
    id_compte TEXT NOT NULL REFERENCES crm.comptes(id_compte) ON DELETE CASCADE,
    type      TEXT NOT NULL CHECK (type IN ('echeance_proche','sp_eleve','demande_devis','evolution_effectif','changement_interlocuteur')),
    date      DATE NOT NULL,
    detail    TEXT,
    cloturee  BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE crm.indisponibilites_ca (
    id_indispo TEXT PRIMARY KEY,
    id_ca      TEXT NOT NULL REFERENCES crm.charges_affaires(id_ca),
    debut      TIMESTAMP NOT NULL,
    fin        TIMESTAMP NOT NULL,
    motif      TEXT,
    CHECK (fin > debut)
);

-- -------------------------------------------------------------------------------------
-- RAG : documents fictifs, recherche plein texte française (pgvector optionnel : 04_pgvector.sql)
-- -------------------------------------------------------------------------------------

CREATE TABLE rag.documents (
    doc_id    TEXT PRIMARY KEY,
    id_compte TEXT REFERENCES crm.comptes(id_compte) ON DELETE CASCADE,   -- NULL pour une fiche offre
    type      TEXT NOT NULL CHECK (type IN ('compte_rendu','note','fiche_offre')),
    date      DATE,
    titre     TEXT NOT NULL,
    contenu   TEXT NOT NULL,
    tsv       TSVECTOR GENERATED ALWAYS AS (
                setweight(to_tsvector('french', coalesce(titre, '')), 'A') ||
                setweight(to_tsvector('french', coalesce(contenu, '')), 'B')) STORED
);
CREATE INDEX ON rag.documents USING GIN (tsv);
CREATE INDEX ON rag.documents (id_compte, date DESC);

-- -------------------------------------------------------------------------------------
-- APP : état applicatif (seules tables en écriture pour l'application)
-- -------------------------------------------------------------------------------------

CREATE TABLE app.tournees (
    id_tournee  TEXT PRIMARY KEY,
    id_ca       TEXT NOT NULL REFERENCES crm.charges_affaires(id_ca),
    cree_le     TIMESTAMPTZ NOT NULL DEFAULT now(),
    horizon     TEXT NOT NULL CHECK (horizon IN ('jour','semaine')),
    date_debut  DATE NOT NULL,
    date_fin    DATE NOT NULL,
    moteur      TEXT NOT NULL CHECK (moteur IN ('ors','haversine')),
    demande     TEXT,                      -- demande en langage naturel d'origine
    resume      JSONB                      -- totaux : visites, km, minutes de route, score cumulé
);

CREATE TABLE app.tournee_etapes (
    id_tournee    TEXT NOT NULL REFERENCES app.tournees(id_tournee) ON DELETE CASCADE,
    jour          DATE NOT NULL,
    rang          SMALLINT NOT NULL,
    id_compte     TEXT REFERENCES crm.comptes(id_compte),
    siret         CHAR(14) REFERENCES sirene.etablissements(siret),   -- prospect hors CRM possible
    arrivee       TIME NOT NULL,
    duree_min     SMALLINT NOT NULL,
    trajet_min    SMALLINT,
    trajet_km     NUMERIC(7,2),
    score         NUMERIC(5,1),
    verrouillee   BOOLEAN NOT NULL DEFAULT FALSE,
    raisons       JSONB,                   -- [{"critere":..., "texte":..., "source":...}]
    PRIMARY KEY (id_tournee, jour, rang),
    CHECK (id_compte IS NOT NULL OR siret IS NOT NULL)
);

CREATE TABLE app.cache_ors (
    cle      TEXT PRIMARY KEY,             -- sha256(endpoint + paramètres + coordonnées arrondies)
    endpoint TEXT NOT NULL CHECK (endpoint IN ('matrix','optimization','directions','snap')),
    reponse  JSONB NOT NULL,
    cree_le  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE app.journal (
    id         BIGSERIAL PRIMARY KEY,
    horodatage TIMESTAMPTZ NOT NULL DEFAULT now(),
    id_ca      TEXT,
    session    TEXT,
    evenement  TEXT NOT NULL,              -- 'chat','sql','ors','refus','quota'
    detail     JSONB                       -- jamais de contenu personnel
);

-- -------------------------------------------------------------------------------------
-- Fonctions utilitaires
-- -------------------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION ref.date_reference() RETURNS DATE
LANGUAGE sql STABLE AS $$ SELECT valeur::date FROM ref.meta WHERE cle = 'date_reference' $$;

CREATE OR REPLACE FUNCTION ref.regle(p_cle TEXT) RETURNS NUMERIC
LANGUAGE sql STABLE AS $$ SELECT valeur FROM ref.regles_metier WHERE cle = p_cle $$;

CREATE OR REPLACE FUNCTION ref.distance_km(lat1 DOUBLE PRECISION, lon1 DOUBLE PRECISION,
                                           lat2 DOUBLE PRECISION, lon2 DOUBLE PRECISION)
RETURNS DOUBLE PRECISION LANGUAGE sql IMMUTABLE AS $$
    SELECT 2 * 6371.0 * asin(sqrt(
        power(sin(radians(lat2 - lat1) / 2), 2) +
        cos(radians(lat1)) * cos(radians(lat2)) * power(sin(radians(lon2 - lon1) / 2), 2)))
$$;
COMMENT ON FUNCTION ref.distance_km IS 'Distance à vol d''oiseau. Pour un temps de trajet, utiliser ORS ; repli : × coef_detour / vitesse_moyenne_kmh.';

-- Chargé d'affaires courant : positionné par l'application à chaque transaction
--   SET LOCAL app.id_ca = 'CA03';
CREATE OR REPLACE FUNCTION app.ca_courant() RETURNS TEXT
LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('app.id_ca', true), '') $$;
