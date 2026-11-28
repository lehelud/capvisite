// Client de l'API CapVisite. Le navigateur n'appelle que nos routes /api/* (même origine) :
// aucune clé, aucun SDK d'IA côté client.

import type { EvenementChat, FicheEntreprise, Moi, Persona, Portefeuille, Sante } from "./types";

export class ErreurApi extends Error {
  constructor(public statut: number, message: string) {
    super(message);
  }
}

async function json<T>(chemin: string, init?: RequestInit): Promise<T> {
  const r = await fetch(chemin, { credentials: "same-origin", cache: "no-store", ...init });
  if (!r.ok) {
    let detail = `Erreur ${r.status}`;
    try {
      const corps = await r.json();
      if (typeof corps?.detail === "string") detail = corps.detail;
    } catch {
      /* corps non JSON */
    }
    throw new ErreurApi(r.status, detail);
  }
  return (await r.json()) as T;
}

export const api = {
  sante: () => json<Sante>("/api/sante"),
  personas: () => json<Persona[]>("/api/personas"),
  choisirPersona: (id_ca: string) =>
    json<{ id_ca: string }>("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id_ca }),
    }),
  moi: () => json<Moi>("/api/moi"),
  portefeuille: () => json<Portefeuille>("/api/portefeuille"),
  fiche: (siren: string) => json<FicheEntreprise>(`/api/entreprises/${encodeURIComponent(siren)}`),
};

/**
 * Envoie un message à l'agent et appelle `surEvenement` pour chaque événement SSE reçu.
 * Le flux est lu au fil de l'eau (fetch + ReadableStream) : statut, outil, resultats, reponse, erreur, fin.
 */
export async function envoyerMessage(
  message: string,
  historique: { role: string; content: string }[],
  surEvenement: (e: EvenementChat) => void,
  signal?: AbortSignal,
): Promise<void> {
  const r = await fetch("/api/chat", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ message, historique }),
    signal,
  });
  if (!r.ok || !r.body) {
    let detail = `Erreur ${r.status}`;
    try {
      const corps = await r.json();
      if (typeof corps?.detail === "string") detail = corps.detail;
    } catch {
      /* rien */
    }
    throw new ErreurApi(r.status, detail);
  }
  const lecteur = r.body.getReader();
  const decodeur = new TextDecoder();
  let tampon = "";
  for (;;) {
    const { value, done } = await lecteur.read();
    if (done) break;
    tampon += decodeur.decode(value, { stream: true });
    let fin: number;
    while ((fin = tampon.indexOf("\n\n")) >= 0) {
      const bloc = tampon.slice(0, fin);
      tampon = tampon.slice(fin + 2);
      const donnees = bloc
        .split("\n")
        .filter((l) => l.startsWith("data:"))
        .map((l) => l.slice(5).trimStart())
        .join("\n");
      if (donnees) {
        try {
          surEvenement(JSON.parse(donnees) as EvenementChat);
        } catch {
          /* événement illisible : ignoré */
        }
      }
    }
  }
}
