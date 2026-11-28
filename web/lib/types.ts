// Types partagés : miroir des réponses de l'API FastAPI (api/index.py, api/tools/portefeuille.py).

export type Statut = "client" | "prospect" | "ancien_client";

export interface Persona {
  id_ca: string;
  prenom: string;
  nom: string;
  departements: string[];
  agence: string;
}

export interface ChargeAffaires extends Persona {
  id_agence: string;
  agence_lat: number;
  agence_lon: number;
  lat_domicile: number | null;
  lon_domicile: number | null;
}

export interface Moi {
  ca: ChargeAffaires | null;
  date_reference: string;
  source: string;
}

export interface Sante {
  llm_backend: string;
  llm_modele: string;
  base: string;
  bandeau: string;
}

/** Compte du portefeuille tel que renvoyé par /api/portefeuille. */
export interface CompteCarte {
  id_compte: string;
  siren: string;
  raison_sociale: string;
  commune: string;
  statut: Statut;
  non_attribue: boolean;
  libelle_tranche_entreprise: string | null;
  libelle_naf: string | null;
  a_sante: boolean;
  a_prevoyance: boolean;
  a_epargne: boolean;
  a_retraite: boolean;
  prochaine_echeance: string | null;
  date_dernier_contact: string | null;
  geo_source: string | null;
  lat: number;
  lon: number;
}

export interface Portefeuille {
  comptes: CompteCarte[];
  count: number;
  source: string;
}

/** Ligne compacte d'un résultat d'outil (search_portefeuille). Champs optionnels selon la vue interrogée. */
export interface LigneResultat {
  id_compte?: string;
  siren?: string;
  siret?: string;
  raison_sociale?: string;
  commune?: string;
  libelle_naf?: string;
  libelle_tranche_entreprise?: string | null;
  statut?: Statut;
  a_sante?: boolean;
  a_prevoyance?: boolean;
  a_epargne?: boolean;
  a_retraite?: boolean;
  jours_avant_echeance?: number | null;
  jours_depuis_contact?: number | null;
  km_vol_oiseau?: number | null;
  minutes_estimees?: number | null;
  geo_source?: string | null;
  lat?: number | null;
  lon?: number | null;
  [cle: string]: unknown;
}

export interface Contrat {
  famille: string;
  offre: string;
  college: string | null;
  date_effet: string;
  date_echeance: string;
  date_resiliation: string | null;
  actif: boolean;
  jours_avant_echeance: number | null;
  nb_beneficiaires: number | null;
  cotisation_annuelle_eur: number | null;
  ratio_sp: number | null;
}

export interface FicheEntreprise {
  type: "compte" | "prospect_froid";
  identite?: Record<string, string | boolean | null>;
  relation_simulee?: Record<string, string | number | boolean | null>;
  familles_detenues?: string[];
  familles_absentes?: string[];
  contrats?: Contrat[];
  interactions?: { date: string; canal: string; objet: string; jours_ecoules: number }[];
  alertes?: { type: string; date: string; detail: string | null }[];
  horaires_visite?: { jour_semaine: number; debut: string; fin: string }[];
  interlocuteurs?: { fonction: string; decideur: boolean }[];
  effectif?: string;
  source: string;
}

/** Événements SSE de /api/chat. */
export type EvenementChat =
  | { type: "statut"; texte: string; intention?: string }
  | { type: "outil"; nom: string; count: number | null; sql: string | null; erreur: string | null; source: string | null }
  | { type: "resultats"; lignes: LigneResultat[]; count: number | null }
  | { type: "reponse"; texte: string }
  | { type: "erreur"; code: string; texte: string }
  | { type: "fin"; intention: string; tokens: number; appels_llm: number; secondes: number };

export interface MessageChat {
  role: "user" | "assistant";
  content: string;
  /** Traces affichées sous la réponse : outils appelés, SQL, sources. */
  preuves?: { nom: string; count: number | null; sql: string | null; erreur: string | null; source: string | null }[];
  meta?: { tokens: number; secondes: number; appels_llm: number };
  erreur?: boolean;
}
