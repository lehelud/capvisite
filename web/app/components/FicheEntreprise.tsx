"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { dateFr, FAMILLES, JOURS, libelleGeo } from "@/lib/format";
import type { FicheEntreprise as Fiche, Statut } from "@/lib/types";
import { BadgeStatut, Pastilles } from "./Pastilles";

/** Fiche d'une entreprise : identité réelle (Insee, Sirene) + relation commerciale SIMULÉE. Lecture seule. */
export function FicheEntreprise({ siren }: { siren: string }) {
  const [fiche, setFiche] = useState<Fiche | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    let actif = true;
    setFiche(null);
    setErreur(null);
    api
      .fiche(siren)
      .then((f) => actif && setFiche(f))
      .catch((e: Error) => actif && setErreur(e.message));
    return () => {
      actif = false;
    };
  }, [siren]);

  if (erreur) return <div className="fiche attention">{erreur}</div>;
  if (!fiche) return <div className="fiche ligne">Chargement de la fiche…</div>;

  const id = fiche.identite ?? {};
  const rel = fiche.relation_simulee ?? {};
  const detenues = new Set(fiche.familles_detenues ?? []);
  const valeurs = Object.fromEntries(FAMILLES.map((f) => [f.champ, detenues.has(f.cle)]));
  const geo = libelleGeo(id.geo_source as string | null);
  const horaires = new Map<number, string[]>();
  for (const h of fiche.horaires_visite ?? []) {
    horaires.set(h.jour_semaine, [...(horaires.get(h.jour_semaine) ?? []), `${h.debut}–${h.fin}`]);
  }

  return (
    <div className="fiche">
      <h3>{String(id.raison_sociale ?? "")}</h3>
      <div className="ligne">
        {String(id.adresse ?? "")} {String(id.code_postal ?? "")} {String(id.commune ?? "")}
      </div>
      <div className="ligne">
        {String(id.libelle_naf ?? "Activité non renseignée")} · {fiche.effectif}
        {id.est_siege === false ? " · établissement secondaire" : ""}
      </div>
      {geo && <div className="attention">{geo}</div>}

      <span className="simulee">Relation commerciale simulée</span>
      <div>
        <BadgeStatut statut={rel.statut as Statut} /> {rel.non_attribue ? <small>(prospect non attribué)</small> : null}
      </div>
      <Pastilles valeurs={valeurs} />
      <div className="ligne">
        Prochaine échéance : {dateFr(rel.prochaine_echeance as string | null)}
        {rel.jours_avant_echeance != null ? ` (${rel.jours_avant_echeance} j)` : ""}
      </div>
      <div className="ligne">
        Dernier contact : {dateFr(rel.date_dernier_contact as string | null)}
        {rel.jours_depuis_contact != null ? ` (il y a ${rel.jours_depuis_contact} j)` : ""}
      </div>

      {(fiche.contrats?.length ?? 0) > 0 && (
        <table>
          <tbody>
            {fiche.contrats!.map((c, i) => (
              <tr key={i}>
                <td>{c.famille.replace("_", " ")}</td>
                <td>{c.actif ? `échéance ${dateFr(c.date_echeance)}` : `résilié le ${dateFr(c.date_resiliation)}`}</td>
                <td>{c.nb_beneficiaires ?? "—"} bén.</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {horaires.size > 0 && (
        <div className="ligne">
          Visite possible :{" "}
          {[...horaires.entries()].map(([j, c]) => `${JOURS[j]} ${c.join(", ")}`).join(" · ")}
        </div>
      )}
      {(fiche.alertes?.length ?? 0) > 0 && (
        <div className="ligne">Alertes : {fiche.alertes!.map((a) => a.detail ?? a.type).join(" ; ")}</div>
      )}
      {(fiche.interlocuteurs?.length ?? 0) > 0 && (
        <div className="ligne">
          Interlocuteurs : {fiche.interlocuteurs!.map((i) => i.fonction + (i.decideur ? " (décideur)" : "")).join(", ")}
        </div>
      )}

      <div className="actions">
        <button disabled title="Disponible avec la construction de tournée (jalon J3)">Ajouter à la tournée</button>
        <button disabled title="Disponible avec la construction de tournée (jalon J3)">Verrouiller l&apos;heure</button>
      </div>
      <div className="source">Source : {fiche.source}</div>
    </div>
  );
}
