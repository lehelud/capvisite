import { COULEURS_STATUT, FAMILLES, LIBELLES_STATUT } from "@/lib/format";
import type { Statut } from "@/lib/types";

/** Pastilles Santé / Prévoyance / Épargne / Retraite : pleines si la famille est détenue (contrat actif). */
export function Pastilles({ valeurs }: { valeurs: Partial<Record<string, unknown>> }) {
  return (
    <div className="pastilles" aria-label="Contrats détenus (relation simulée)">
      {FAMILLES.map((f) => {
        const detenue = Boolean(valeurs[f.champ]);
        return (
          <span key={f.cle} className={`pastille${detenue ? " pleine" : ""}`} title={detenue ? "Détenu" : "Non détenu"}>
            {f.libelle}
          </span>
        );
      })}
    </div>
  );
}

export function BadgeStatut({ statut }: { statut?: Statut | null }) {
  if (!statut) return null;
  return (
    <span className="badge-statut" style={{ background: COULEURS_STATUT[statut] }}>
      {LIBELLES_STATUT[statut]}
    </span>
  );
}
