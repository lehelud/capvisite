-- =====================================================================================
-- Référentiels et paramètres. Les nomenclatures volumineuses (NAF, communes, catégories juridiques)
-- sont chargées par scripts/load_ref.py depuis leurs sources officielles ; ici : ce qui est court et stable.
-- =====================================================================================

INSERT INTO ref.meta (cle, valeur) VALUES
    ('date_reference',  '2026-12-01'),
    ('version_schema',  '1'),
    ('zone',            '29,56'),
    ('graine_crm',      '42'),
    ('millesime_sirene', 'à renseigner par load_sirene.py')
ON CONFLICT (cle) DO UPDATE SET valeur = EXCLUDED.valeur;

-- Tranches d'effectifs Insee (codes officiels). effectif_estime = valeur centrale arrondie.
INSERT INTO ref.tranches_effectifs (code, libelle, effectif_min, effectif_max, effectif_estime, segment) VALUES
    ('NN', 'Non employeuse ou effectif non renseigné', NULL, NULL, NULL, NULL),
    ('00', '0 salarié',            0,     0,     0,     'TPE'),
    ('01', '1 ou 2 salariés',      1,     2,     2,     'TPE'),
    ('02', '3 à 5 salariés',       3,     5,     4,     'TPE'),
    ('03', '6 à 9 salariés',       6,     9,     8,     'TPE'),
    ('11', '10 à 19 salariés',     10,    19,    15,    'PME'),
    ('12', '20 à 49 salariés',     20,    49,    35,    'PME'),
    ('21', '50 à 99 salariés',     50,    99,    75,    'PME'),
    ('22', '100 à 199 salariés',   100,   199,   150,   'PME'),
    ('31', '200 à 249 salariés',   200,   249,   225,   'PME'),
    ('32', '250 à 499 salariés',   250,   499,   375,   'ETI'),
    ('41', '500 à 999 salariés',   500,   999,   750,   'ETI'),
    ('42', '1 000 à 1 999 salariés', 1000, 1999, 1500,  'ETI'),
    ('51', '2 000 à 4 999 salariés', 2000, 4999, 3500,  'ETI'),
    ('52', '5 000 à 9 999 salariés', 5000, 9999, 7500,  'GE'),
    ('53', '10 000 salariés et plus', 10000, NULL, 10000, 'GE')
ON CONFLICT (code) DO NOTHING;

-- Sections NAF rév. 2 (les sections NAF 2025 sont chargées par load_ref.py depuis le fichier Insee)
INSERT INTO ref.naf_sections (nomenclature, section, libelle, secteur_regroupe) VALUES
    ('NAFRev2','A','Agriculture, sylviculture et pêche','Agriculture'),
    ('NAFRev2','B','Industries extractives','Industrie'),
    ('NAFRev2','C','Industrie manufacturière','Industrie'),
    ('NAFRev2','D','Production et distribution d''électricité, de gaz, de vapeur et d''air conditionné','Énergie et environnement'),
    ('NAFRev2','E','Production et distribution d''eau ; assainissement, gestion des déchets et dépollution','Énergie et environnement'),
    ('NAFRev2','F','Construction','BTP'),
    ('NAFRev2','G','Commerce ; réparation d''automobiles et de motocycles','Commerce'),
    ('NAFRev2','H','Transports et entreposage','Transport et logistique'),
    ('NAFRev2','I','Hébergement et restauration','Hôtellerie-restauration'),
    ('NAFRev2','J','Information et communication','Numérique et communication'),
    ('NAFRev2','K','Activités financières et d''assurance','Finance et assurance'),
    ('NAFRev2','L','Activités immobilières','Immobilier'),
    ('NAFRev2','M','Activités spécialisées, scientifiques et techniques','Services aux entreprises'),
    ('NAFRev2','N','Activités de services administratifs et de soutien','Services aux entreprises'),
    ('NAFRev2','O','Administration publique','Secteur public'),
    ('NAFRev2','P','Enseignement','Enseignement'),
    ('NAFRev2','Q','Santé humaine et action sociale','Santé et action sociale'),
    ('NAFRev2','R','Arts, spectacles et activités récréatives','Culture et loisirs'),
    ('NAFRev2','S','Autres activités de services','Services aux particuliers'),
    ('NAFRev2','T','Activités des ménages en tant qu''employeurs','Ménages employeurs'),
    ('NAFRev2','U','Activités extra-territoriales','Extra-territorial')
ON CONFLICT DO NOTHING;

-- Jours fériés (métropole) 2026-2027
INSERT INTO ref.jours_feries (jour, libelle) VALUES
    ('2026-01-01','Jour de l''an'), ('2026-04-06','Lundi de Pâques'), ('2026-05-01','Fête du travail'),
    ('2026-05-08','Victoire 1945'), ('2026-05-14','Ascension'), ('2026-05-25','Lundi de Pentecôte'),
    ('2026-07-14','Fête nationale'), ('2026-08-15','Assomption'), ('2026-11-01','Toussaint'),
    ('2026-11-11','Armistice 1918'), ('2026-12-25','Noël'),
    ('2027-01-01','Jour de l''an'), ('2027-03-29','Lundi de Pâques'), ('2027-05-01','Fête du travail'),
    ('2027-05-06','Ascension'), ('2027-05-08','Victoire 1945'), ('2027-05-17','Lundi de Pentecôte'),
    ('2027-07-14','Fête nationale'), ('2027-08-15','Assomption'), ('2027-11-01','Toussaint'),
    ('2027-11-11','Armistice 1918'), ('2027-12-25','Noël')
ON CONFLICT DO NOTHING;

-- Règles métier (tous les seuils de l'application)
INSERT INTO ref.regles_metier (cle, valeur, unite, description) VALUES
    -- journée type
    ('heure_debut_journee',        8.5,  'h',    'Départ au plus tôt (8,5 = 08:30)'),
    ('heure_fin_journee',          18,   'h',    'Retour au plus tard'),
    ('pause_dejeuner_debut_min',   12,   'h',    'Début de la fenêtre de pause déjeuner'),
    ('pause_dejeuner_fin_max',     14,   'h',    'Fin de la fenêtre de pause déjeuner'),
    ('pause_dejeuner_duree',       45,   'min',  'Durée de la pause déjeuner'),
    ('max_visites_jour',           7,    'nb',   'Plafond de visites par jour'),
    ('max_visites_semaine',        28,   'nb',   'Plafond de visites par semaine'),
    ('duree_visite_TPE',           30,   'min',  'Durée sur place, TPE'),
    ('duree_visite_PME',           45,   'min',  'Durée sur place, PME'),
    ('duree_visite_ETI',           60,   'min',  'Durée sur place, ETI'),
    ('duree_visite_GE',            75,   'min',  'Durée sur place, grande entreprise'),
    ('duree_visite_defaut',        40,   'min',  'Durée si segment inconnu'),
    ('marge_stationnement',        5,    'min',  'Ajoutée à chaque arrivée'),
    -- sélection et score
    ('seuil_echeance_j',           120,  'jours','Une échéance dans ce délai compte comme « proche »'),
    ('seuil_contact_ancien_j',     180,  'jours','Au-delà, le contact est jugé ancien'),
    ('seuil_ratio_sp',             1.0,  'ratio','S/P au-delà duquel on signale un risque'),
    ('delai_min_entre_visites_j',  30,   'jours','Pas de nouvelle visite d''un même compte avant ce délai'),
    ('exclusion_apres_retrait_j',  30,   'jours','Un compte retiré par le CA n''est plus proposé pendant ce délai'),
    ('min_prospects_semaine',      0,    'nb',   'Nombre minimal de prospects par semaine (0 = pas de contrainte)'),
    ('max_resultats_recherche',    50,   'nb',   'Lignes renvoyées au LLM au maximum'),
    ('max_candidats_solveur',      40,   'nb',   'Candidats envoyés au solveur par jour'),
    ('rayon_defaut_min',           45,   'min',  'Temps de trajet maximal par défaut depuis le point de départ'),
    -- routage
    ('coef_detour',                1.3,  'ratio','Repli haversine : distance routière ≈ vol d''oiseau × coef'),
    ('vitesse_moyenne_kmh',        45,   'km/h', 'Repli haversine : vitesse moyenne'),
    ('ecart_charge_max',           0.3,  'ratio','Alerte si un jour s''écarte de plus de 30 % de la charge moyenne'),
    ('ors_max_vehicules',          3,    'nb',   'Limite par requête de l''endpoint optimization (plan gratuit)'),
    ('ors_max_points_directions',  50,   'nb',   'Limite de points par itinéraire'),
    ('ors_max_cellules_matrix',    3500, 'nb',   'Limite origines × destinations par requête matrix'),
    ('ors_quota_matrix_jour',      500,  'nb',   'Quota quotidien indicatif (à vérifier dans le tableau de bord)'),
    ('ors_quota_optimization_jour',500,  'nb',   'Quota quotidien indicatif (à vérifier dans le tableau de bord)'),
    ('ors_quota_directions_jour',  2000, 'nb',   'Quota quotidien indicatif (à vérifier dans le tableau de bord)'),
    -- application publique
    ('max_messages_session_heure', 30,   'nb',   'Limitation de débit par session'),
    ('max_tournees_ip_jour',       20,   'nb',   'Limitation de débit par adresse IP')
ON CONFLICT (cle) DO UPDATE SET valeur = EXCLUDED.valeur, unite = EXCLUDED.unite, description = EXCLUDED.description;

-- Poids du score de pertinence par objectif (somme = 1 par objectif)
INSERT INTO ref.poids_score (objectif, critere, poids) VALUES
    ('multi_equipement','multi_equipement',0.35), ('multi_equipement','potentiel',0.15),
    ('multi_equipement','echeance',0.10),         ('multi_equipement','anciennete_contact',0.15),
    ('multi_equipement','signal_rag',0.15),       ('multi_equipement','risque',0.00),
    ('multi_equipement','priorite_manuelle',0.10),
    ('renouvellement','echeance',0.40),           ('renouvellement','risque',0.20),
    ('renouvellement','anciennete_contact',0.15), ('renouvellement','signal_rag',0.15),
    ('renouvellement','potentiel',0.00),          ('renouvellement','multi_equipement',0.00),
    ('renouvellement','priorite_manuelle',0.10),
    ('prospection','potentiel',0.50),             ('prospection','signal_rag',0.20),
    ('prospection','anciennete_contact',0.10),    ('prospection','priorite_manuelle',0.20),
    ('prospection','echeance',0.00),              ('prospection','risque',0.00),
    ('prospection','multi_equipement',0.00),
    ('fidelisation','risque',0.35),               ('fidelisation','anciennete_contact',0.25),
    ('fidelisation','signal_rag',0.20),           ('fidelisation','echeance',0.10),
    ('fidelisation','priorite_manuelle',0.10),    ('fidelisation','potentiel',0.00),
    ('fidelisation','multi_equipement',0.00)
ON CONFLICT DO NOTHING;

-- Agences et chargés d'affaires FICTIFS (adresses fictives, positions = centre-ville approximatif)
INSERT INTO crm.agences (id_agence, nom, code_commune, adresse, lat, lon) VALUES
    ('AG56', 'Agence Exemplia Vannes',  '56260', 'Adresse fictive', 47.6582, -2.7608),
    ('AG29', 'Agence Exemplia Quimper', '29232', 'Adresse fictive', 47.9960, -4.1024)
ON CONFLICT DO NOTHING;

INSERT INTO crm.charges_affaires (id_ca, prenom, nom, id_agence, departements) VALUES
    ('CA01', 'Camille', 'Exemple',   'AG56', '{56}'),
    ('CA02', 'Yann',    'Démo',      'AG56', '{56}'),
    ('CA03', 'Nolwenn', 'Fictif',    'AG56', '{56,29}'),
    ('CA04', 'Erwan',   'Exemplaire','AG29', '{29}'),
    ('CA05', 'Maïwenn', 'Témoin',    'AG29', '{29}'),
    ('CA06', 'Loïc',    'Modèle',    'AG29', '{29,56}')
ON CONFLICT DO NOTHING;
