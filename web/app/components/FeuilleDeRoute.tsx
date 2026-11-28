"use client";

import type { LigneResultat } from "@/lib/types";
import { BadgeStatut, Pastilles } from "./Pastilles";

interface Props {
  resultats: LigneResultat[];
  total: number | null;
  selection: string | null;
  surSelection: (siren: string | null) => void;
}

/**
 * Feuille de route. Tant que la construction de tournée (jalon J3) n'existe pas, elle liste les comptes
 * trouvés par la dernière recherche de l'agent ; l'ordre affiché n'est PAS un ordre de visite.
 */
export function FeuilleDeRoute({ resultats, total, selection, surSelection }: Props) {
  return (
    <section className="feuille" aria-label="Feuille de route">
      <header>
        <h2>Feuille de route</h2>
        <span className="note">
          {resultats.length
            ? `Dernière recherche : ${total ?? resultats.length} compte(s)${
                total && total > resultats.length ? `, ${resultats.length} affichés` : ""
              } — ordre non optimisé`
            : "La tournée optimisée (heures, km, temps de route) arrive au jalon J3."}
        </span>
      </header>
      {resultats.length === 0 ? (
        <div className="vide">
          Posez une question à l&apos;agent (par exemple « Clients santé sans prévoyance à moins de 30 min de
          l&apos;agence ») : les comptes trouvés s&apos;afficheront ici et seront surlignés sur la carte.
        </div>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Entreprise</th>
              <th>Commune</th>
              <th>Statut et contrats (simulés)</th>
              <th>Échéance</th>
              <th>Dernier contact</th>
              <th>Distance</th>
            </tr>
          </thead>
          <tbody>
            {resultats.map((r, i) => (
              <tr
                key={`${r.siren ?? r.siret ?? i}`}
                className={r.siren && r.siren === selection ? "selectionne" : ""}
                onClick={() => surSelection(r.siren ?? null)}
              >
                <td>
                  <strong>{r.raison_sociale}</strong>
                  <div style={{ fontSize: 11, color: "var(--texte-doux)" }}>
                    {r.libelle_naf ?? ""} · {r.libelle_tranche_entreprise ?? "effectif non renseigné"}
                  </div>
                </td>
                <td>{r.commune}</td>
                <td>
                  <BadgeStatut statut={r.statut} />
                  {"a_sante" in r && <Pastilles valeurs={r} />}
                </td>
                <td>{r.jours_avant_echeance != null ? `${r.jours_avant_echeance} j` : "—"}</td>
                <td>{r.jours_depuis_contact != null ? `il y a ${r.jours_depuis_contact} j` : "—"}</td>
                <td>
                  {r.km_vol_oiseau != null ? `${r.km_vol_oiseau} km` : "—"}
                  {r.minutes_estimees != null && (
                    <div style={{ fontSize: 11, color: "var(--texte-doux)" }}>≈ {r.minutes_estimees} min (estimé)</div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
