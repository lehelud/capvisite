// Mise en forme partagée (dates, statuts, couleurs). Aucune donnée métier calculée ici.

import type { Statut } from "./types";

export const COULEURS_STATUT: Record<Statut, string> = {
  client: "#1f9d55",
  prospect: "#2563eb",
  ancien_client: "#e07b00",
};

export const LIBELLES_STATUT: Record<Statut, string> = {
  client: "Client",
  prospect: "Prospect",
  ancien_client: "Ancien client",
};

export const FAMILLES = [
  { cle: "sante_collective", champ: "a_sante", libelle: "Santé" },
  { cle: "prevoyance_collective", champ: "a_prevoyance", libelle: "Prévoyance" },
  { cle: "epargne_salariale", champ: "a_epargne", libelle: "Épargne" },
  { cle: "retraite_collective", champ: "a_retraite", libelle: "Retraite" },
] as const;

export const JOURS = ["", "Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];

export function dateFr(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [a, m, j] = iso.slice(0, 10).split("-");
  return `${j}/${m}/${a}`;
}

export function libelleGeo(geo: string | null | undefined): string | null {
  if (!geo || geo === "insee_geoloc") return null;
  if (geo === "centroide_commune") return "Position approximative (centre de la commune)";
  if (geo === "insee_stock") return "Position issue du stock Sirene (moins précise)";
  return `Position : ${geo}`;
}
