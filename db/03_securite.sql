-- =====================================================================================
-- Rôles et droits. Deux rôles techniques (NOLOGIN) dont l'utilisateur de connexion est membre :
--   capvisite_agent : lecture seule des vues agent.* (requêtes SQL rédigées par le LLM)
--   capvisite_app   : lecture des vues + écriture dans app.* (tournées, cache, journal)
--
-- Séquence côté application pour une requête de l'agent (api/core/db.py) :
--   BEGIN READ ONLY;
--   SET LOCAL statement_timeout = '5s';
--   SET LOCAL app.id_ca = '<id_ca de la session>';   -- jamais fourni par le LLM
--   SET LOCAL ROLE capvisite_agent;
--   <SELECT/WITH validé par le garde-fou>;
--   ROLLBACK;
-- =====================================================================================

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'capvisite_agent') THEN
        CREATE ROLE capvisite_agent NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'capvisite_app') THEN
        CREATE ROLE capvisite_app NOLOGIN;
    END IF;
END $$;

-- L'utilisateur de connexion (propriétaire du schéma) doit pouvoir endosser ces rôles
DO $$ BEGIN
    EXECUTE format('GRANT capvisite_agent, capvisite_app TO %I', current_user);
END $$;

-- Par défaut, rien
REVOKE ALL ON SCHEMA ref, sirene, crm, rag, app, agent FROM PUBLIC;

-- Agent : uniquement les vues agent.* et les fonctions utilitaires
GRANT USAGE ON SCHEMA agent, ref TO capvisite_agent;
GRANT SELECT ON ALL TABLES IN SCHEMA agent TO capvisite_agent;
GRANT EXECUTE ON FUNCTION ref.date_reference(), ref.regle(TEXT),
      ref.distance_km(DOUBLE PRECISION, DOUBLE PRECISION, DOUBLE PRECISION, DOUBLE PRECISION)
      TO capvisite_agent;
-- ref.regle et ref.date_reference lisent ref.* : on les exécute avec les droits du propriétaire
ALTER FUNCTION ref.regle(TEXT)      SECURITY DEFINER SET search_path = ref, pg_temp;
ALTER FUNCTION ref.date_reference() SECURITY DEFINER SET search_path = ref, pg_temp;

-- Application : vues + écriture app.*
GRANT USAGE ON SCHEMA agent, ref, app TO capvisite_app;
GRANT SELECT ON ALL TABLES IN SCHEMA agent TO capvisite_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON app.tournees, app.tournee_etapes, app.cache_ors TO capvisite_app;
GRANT SELECT, INSERT ON app.journal TO capvisite_app;
GRANT USAGE ON SEQUENCE app.journal_id_seq TO capvisite_app;
GRANT EXECUTE ON FUNCTION ref.date_reference(), ref.regle(TEXT), app.ca_courant(),
      ref.distance_km(DOUBLE PRECISION, DOUBLE PRECISION, DOUBLE PRECISION, DOUBLE PRECISION)
      TO capvisite_app;

-- Défense en profondeur : empêcher une requête SELECT de changer de CA via set_config().
-- (Le garde-fou Python l'interdit déjà. Sur un Postgres managé sans superutilisateur, ce REVOKE
--  peut être refusé : on l'ignore alors, le garde-fou reste la barrière principale.)
DO $$ BEGIN
    REVOKE EXECUTE ON FUNCTION pg_catalog.set_config(TEXT, TEXT, BOOLEAN) FROM PUBLIC;
    GRANT  EXECUTE ON FUNCTION pg_catalog.set_config(TEXT, TEXT, BOOLEAN) TO capvisite_app;
    EXECUTE format('GRANT EXECUTE ON FUNCTION pg_catalog.set_config(TEXT, TEXT, BOOLEAN) TO %I', current_user);
EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'REVOKE set_config impossible sur cette instance : garde-fou applicatif seul.';
END $$;

ALTER ROLE capvisite_agent SET statement_timeout = '5s';
