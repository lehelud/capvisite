-- =====================================================================================
-- Vues « agent » : la SEULE surface que l'outil sql_query peut lire (comme describe_schema / sql_query
-- dans le chatbot de conformité). Elles :
--   - filtrent sur le chargé d'affaires courant (app.ca_courant(), positionné par l'application) ;
--   - joignent Sirene (réel) et CRM (fictif) pour donner des colonnes prêtes à l'emploi ;
--   - calculent les indicateurs par rapport à ref.date_reference() (jamais CURRENT_DATE).
-- security_barrier : les filtres de cloisonnement sont évalués avant les conditions de l'utilisateur.
-- =====================================================================================

CREATE SCHEMA IF NOT EXISTS agent;

-- Périmètre interne (non exposé à l'agent) : comptes visibles par le CA courant
CREATE OR REPLACE VIEW app.perimetre WITH (security_barrier) AS
SELECT c.id_compte
FROM crm.comptes c
JOIN sirene.etablissements e ON e.siret = c.siret_visite
WHERE c.id_ca = app.ca_courant()
   OR (c.id_ca IS NULL AND c.statut = 'prospect'
       AND EXISTS (SELECT 1 FROM crm.charges_affaires ca
                   WHERE ca.id_ca = app.ca_courant() AND e.departement = ANY (ca.departements)));

-- Chargé d'affaires courant et son point de départ
CREATE OR REPLACE VIEW agent.ca WITH (security_barrier) AS
SELECT ca.id_ca, ca.prenom, ca.nom, ca.departements,
       ag.id_agence, ag.nom AS agence, ag.lat AS agence_lat, ag.lon AS agence_lon,
       ca.lat_domicile, ca.lon_domicile
FROM crm.charges_affaires ca
JOIN crm.agences ag USING (id_agence)
WHERE ca.id_ca = app.ca_courant();

-- Contrats du portefeuille, avec statut à la date de référence
CREATE OR REPLACE VIEW agent.contrats WITH (security_barrier) AS
SELECT ct.id_contrat, ct.id_compte, c.siren, ct.famille, ct.offre, ct.college,
       ct.date_effet, ct.date_echeance, ct.date_resiliation,
       (ct.date_effet <= ref.date_reference()
        AND (ct.date_resiliation IS NULL OR ct.date_resiliation > ref.date_reference())) AS actif,
       CASE WHEN ct.date_resiliation IS NULL OR ct.date_resiliation > ref.date_reference()
            THEN ct.date_echeance - ref.date_reference() END                          AS jours_avant_echeance,
       ct.nb_beneficiaires, ct.cotisation_annuelle_eur, ct.ratio_sp
FROM crm.contrats ct
JOIN crm.comptes c USING (id_compte)
WHERE c.id_compte IN (SELECT id_compte FROM app.perimetre);

-- Portefeuille : une ligne par compte (clients, prospects, anciens clients) du CA courant,
-- + prospects CRM non attribués de son secteur.
CREATE OR REPLACE VIEW agent.comptes WITH (security_barrier) AS
WITH perimetre AS (
    SELECT c.* FROM crm.comptes c WHERE c.id_compte IN (SELECT id_compte FROM app.perimetre)
),
ctr AS (
    SELECT ct.id_compte,
           bool_or(ct.famille = 'sante_collective'      AND actif) AS a_sante,
           bool_or(ct.famille = 'prevoyance_collective' AND actif) AS a_prevoyance,
           bool_or(ct.famille = 'epargne_salariale'     AND actif) AS a_epargne,
           bool_or(ct.famille = 'retraite_collective'   AND actif) AS a_retraite,
           sum(ct.nb_beneficiaires)   FILTER (WHERE actif AND ct.famille = 'sante_collective') AS nb_beneficiaires_sante,
           sum(ct.cotisation_annuelle_eur) FILTER (WHERE actif)                               AS cotisations_annuelles_eur,
           min(ct.date_echeance)      FILTER (WHERE actif AND ct.date_echeance >= ref.date_reference()) AS prochaine_echeance,
           max(ct.ratio_sp)           FILTER (WHERE actif)                                    AS ratio_sp_max
    FROM (
        SELECT ct.*,
               (ct.date_effet <= ref.date_reference()
                AND (ct.date_resiliation IS NULL OR ct.date_resiliation > ref.date_reference())) AS actif
        FROM crm.contrats ct
    ) ct
    GROUP BY ct.id_compte
),
al AS (
    SELECT id_compte, count(*) AS nb_alertes_ouvertes, array_agg(DISTINCT type) AS types_alertes
    FROM crm.alertes WHERE NOT cloturee GROUP BY id_compte
)
SELECT p.id_compte,
       p.siren,
       p.siret_visite                                                     AS siret,
       coalesce(ul.denomination, ul.denomination_usuelle, e.enseigne, e.denomination_usuelle) AS raison_sociale,
       e.enseigne,
       e.est_siege,
       e.activite_principale                                              AS code_naf,
       naf.libelle                                                        AS libelle_naf,
       sec.secteur_regroupe,
       ul.tranche_effectifs                                               AS tranche_effectifs_entreprise,
       te.libelle                                                         AS libelle_tranche_entreprise,
       te.effectif_estime                                                 AS effectif_estime_entreprise,
       te.segment,
       e.tranche_effectifs                                                AS tranche_effectifs_etablissement,
       ul.categorie_entreprise,
       ul.categorie_juridique,
       e.adresse, e.code_postal, e.libelle_commune AS commune, e.code_commune, e.departement,
       coalesce(e.lat_route, e.lat) AS lat,
       coalesce(e.lon_route, e.lon) AS lon,
       e.geo_source,
       p.statut,
       p.id_ca,
       (p.id_ca IS NULL)                                                  AS non_attribue,
       p.potentiel_annuel_eur,
       p.date_dernier_contact,
       ref.date_reference() - p.date_dernier_contact                     AS jours_depuis_contact,
       p.priorite_manuelle,
       coalesce(ctr.a_sante, false)      AS a_sante,
       coalesce(ctr.a_prevoyance, false) AS a_prevoyance,
       coalesce(ctr.a_epargne, false)    AS a_epargne,
       coalesce(ctr.a_retraite, false)   AS a_retraite,
       ctr.nb_beneficiaires_sante,
       ctr.cotisations_annuelles_eur,
       ctr.prochaine_echeance,
       ctr.prochaine_echeance - ref.date_reference()                     AS jours_avant_echeance,
       ctr.ratio_sp_max,
       coalesce(al.nb_alertes_ouvertes, 0) AS nb_alertes_ouvertes,
       al.types_alertes
FROM perimetre p
JOIN sirene.unites_legales ul ON ul.siren = p.siren
JOIN sirene.etablissements e  ON e.siret  = p.siret_visite
LEFT JOIN ref.naf naf          ON naf.code = e.activite_principale
                              AND naf.nomenclature = coalesce(e.nomenclature_activite, 'NAFRev2')
LEFT JOIN ref.naf_sections sec ON sec.nomenclature = naf.nomenclature AND sec.section = naf.section
LEFT JOIN ref.tranches_effectifs te ON te.code = ul.tranche_effectifs
LEFT JOIN ctr ON ctr.id_compte = p.id_compte
LEFT JOIN al  ON al.id_compte  = p.id_compte;

-- Univers de prospection : établissements Sirene RÉELS du secteur du CA, absents du CRM.
-- Ce sont des « prospects froids » : aucune donnée CRM, uniquement de l'information publique.
CREATE OR REPLACE VIEW agent.univers_prospection WITH (security_barrier) AS
SELECT e.siret, e.siren,
       coalesce(ul.denomination, ul.denomination_usuelle, e.enseigne, e.denomination_usuelle) AS raison_sociale,
       e.enseigne, e.est_siege,
       e.activite_principale AS code_naf, naf.libelle AS libelle_naf, sec.secteur_regroupe,
       ul.tranche_effectifs  AS tranche_effectifs_entreprise, te.libelle AS libelle_tranche_entreprise,
       te.effectif_estime    AS effectif_estime_entreprise, te.segment,
       e.tranche_effectifs   AS tranche_effectifs_etablissement,
       ul.categorie_entreprise, ul.categorie_juridique, ul.date_creation,
       e.adresse, e.code_postal, e.libelle_commune AS commune, e.code_commune, e.departement,
       coalesce(e.lat_route, e.lat) AS lat, coalesce(e.lon_route, e.lon) AS lon, e.geo_source
FROM sirene.etablissements e
JOIN sirene.unites_legales ul ON ul.siren = e.siren
LEFT JOIN ref.naf naf          ON naf.code = e.activite_principale
                              AND naf.nomenclature = coalesce(e.nomenclature_activite, 'NAFRev2')
LEFT JOIN ref.naf_sections sec ON sec.nomenclature = naf.nomenclature AND sec.section = naf.section
LEFT JOIN ref.tranches_effectifs te ON te.code = ul.tranche_effectifs
WHERE e.etat_administratif = 'A'
  AND EXISTS (SELECT 1 FROM crm.charges_affaires ca
              WHERE ca.id_ca = app.ca_courant() AND e.departement = ANY (ca.departements))
  AND NOT EXISTS (SELECT 1 FROM crm.comptes c WHERE c.siren = e.siren);

CREATE OR REPLACE VIEW agent.interactions WITH (security_barrier) AS
SELECT i.id_interaction, i.id_compte, c.siren, i.date, i.canal, i.objet, i.doc_id,
       ref.date_reference() - i.date AS jours_ecoules
FROM crm.interactions i JOIN crm.comptes c USING (id_compte)
WHERE c.id_compte IN (SELECT id_compte FROM app.perimetre);

CREATE OR REPLACE VIEW agent.alertes WITH (security_barrier) AS
SELECT a.id_alerte, a.id_compte, c.siren, a.type, a.date, a.detail, a.cloturee
FROM crm.alertes a JOIN crm.comptes c USING (id_compte)
WHERE c.id_compte IN (SELECT id_compte FROM app.perimetre);

CREATE OR REPLACE VIEW agent.opportunites WITH (security_barrier) AS
SELECT o.id_opportunite, o.id_compte, c.siren, o.famille, o.etape, o.montant_estime_eur, o.date_cible
FROM crm.opportunites o JOIN crm.comptes c USING (id_compte)
WHERE c.id_compte IN (SELECT id_compte FROM app.perimetre);

CREATE OR REPLACE VIEW agent.interlocuteurs WITH (security_barrier) AS
SELECT it.id_interlocuteur, it.id_compte, c.siren, it.fonction, it.decideur
FROM crm.interlocuteurs it JOIN crm.comptes c USING (id_compte)
WHERE c.id_compte IN (SELECT id_compte FROM app.perimetre);

CREATE OR REPLACE VIEW agent.horaires_visite WITH (security_barrier) AS
SELECT h.id_compte, c.siren, h.jour_semaine, h.debut, h.fin
FROM crm.horaires_visite h JOIN crm.comptes c USING (id_compte)
WHERE c.id_compte IN (SELECT id_compte FROM app.perimetre);

CREATE OR REPLACE VIEW agent.rdv WITH (security_barrier) AS
SELECT r.id_rdv, r.id_compte, c.siren, r.debut, r.fin, r.statut
FROM crm.rdv r JOIN crm.comptes c USING (id_compte)
WHERE r.id_ca = app.ca_courant() AND r.statut <> 'annule';

CREATE OR REPLACE VIEW agent.indisponibilites WITH (security_barrier) AS
SELECT id_indispo, debut, fin, motif
FROM crm.indisponibilites_ca
WHERE id_ca = app.ca_courant();

-- Documents RAG accessibles : ceux des comptes du CA + fiches offres (communes à tous)
CREATE OR REPLACE VIEW agent.documents WITH (security_barrier) AS
SELECT d.doc_id, d.id_compte, c.siren, d.type, d.date, d.titre, d.contenu, d.tsv
FROM rag.documents d
LEFT JOIN crm.comptes c USING (id_compte)
WHERE d.type = 'fiche_offre' OR c.id_compte IN (SELECT id_compte FROM app.perimetre);

-- Paramètres (lecture seule, non sensibles)
CREATE OR REPLACE VIEW agent.regles_metier AS SELECT * FROM ref.regles_metier;
CREATE OR REPLACE VIEW agent.poids_score   AS SELECT * FROM ref.poids_score;
CREATE OR REPLACE VIEW agent.meta          AS SELECT * FROM ref.meta;
CREATE OR REPLACE VIEW agent.jours_feries  AS SELECT * FROM ref.jours_feries;

COMMENT ON VIEW agent.comptes IS 'Portefeuille du CA courant. Identité/NAF/effectifs/adresse : Insee Sirene (réel). Statut, contrats, contacts : CRM simulé.';
COMMENT ON VIEW agent.univers_prospection IS 'Établissements Sirene réels du secteur, absents du CRM : prospects froids, information publique uniquement.';
COMMENT ON COLUMN agent.comptes.effectif_estime_entreprise IS 'Valeur centrale de la tranche Insee : estimation, à présenter comme telle.';
