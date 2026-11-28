"use client";

import { useEffect, useRef, useState } from "react";
import { envoyerMessage } from "@/lib/api";
import type { EvenementChat, LigneResultat, MessageChat } from "@/lib/types";

const SUGGESTIONS = [
  "Quels clients santé sans prévoyance ont une échéance dans les 90 jours ?",
  "Trouve-moi des prospects BTP de plus de 50 salariés à moins de 30 min de l'agence.",
  "Quels clients n'ai-je pas vus depuis plus de 6 mois ?",
  "Quelles entreprises ont un rapport S/P supérieur à 100 % ?",
];

interface Props {
  actif: boolean;
  surResultats: (lignes: LigneResultat[], total: number | null) => void;
}

/** Chat avec l'agent : envoie le message, affiche la progression (SSE), la réponse et ses preuves (SQL, sources). */
export function Chat({ actif, surResultats }: Props) {
  const [messages, setMessages] = useState<MessageChat[]>([]);
  const [saisie, setSaisie] = useState("");
  const [enCours, setEnCours] = useState(false);
  const [statut, setStatut] = useState<string | null>(null);
  const fil = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fil.current?.scrollTo({ top: fil.current.scrollHeight, behavior: "smooth" });
  }, [messages, statut]);

  async function envoyer(texte: string) {
    const message = texte.trim();
    if (!message || enCours || !actif) return;
    const historique = messages.filter((m) => !m.erreur).map((m) => ({ role: m.role, content: m.content }));
    setMessages((m) => [...m, { role: "user", content: message }]);
    setSaisie("");
    setEnCours(true);
    setStatut("Envoi…");

    const reponse: MessageChat = { role: "assistant", content: "", preuves: [] };
    const traiter = (e: EvenementChat) => {
      switch (e.type) {
        case "statut":
          setStatut(e.texte);
          break;
        case "outil":
          reponse.preuves!.push({ nom: e.nom, count: e.count, sql: e.sql, erreur: e.erreur, source: e.source });
          break;
        case "resultats":
          surResultats(e.lignes, e.count);
          break;
        case "reponse":
          reponse.content = e.texte;
          break;
        case "erreur":
          reponse.content = e.texte;
          reponse.erreur = true;
          break;
        case "fin":
          reponse.meta = { tokens: e.tokens, secondes: e.secondes, appels_llm: e.appels_llm };
          break;
      }
    };
    try {
      await envoyerMessage(message, historique, traiter);
    } catch (err) {
      reponse.content = (err as Error).message || "Le service est indisponible.";
      reponse.erreur = true;
    } finally {
      if (!reponse.content) {
        reponse.content = "Aucune réponse reçue.";
        reponse.erreur = true;
      }
      setMessages((m) => [...m, reponse]);
      setEnCours(false);
      setStatut(null);
    }
  }

  return (
    <section className="chat" aria-label="Conversation avec CapVisite">
      <div className="fil" ref={fil}>
        {messages.length === 0 && (
          <div className="accueil">
            {actif ? (
              <>
                Bonjour, je suis CapVisite, votre copilote de tournée. Je cherche dans votre portefeuille et justifie chaque
                réponse (requête SQL, source). La construction de tournée arrive bientôt.
                <div className="suggestions">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} onClick={() => envoyer(s)}>
                      {s}
                    </button>
                  ))}
                </div>
              </>
            ) : (
              "Choisissez d'abord un persona (« Je suis… ») en haut à droite."
            )}
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`bulle ${m.role}${m.erreur ? " erreur" : ""}`}>
            {m.content}
            {m.role === "assistant" && (m.preuves?.length ?? 0) > 0 && (
              <details className="preuves">
                <summary>
                  Preuves : {m.preuves!.map((p) => `${p.nom} (${p.erreur ? "erreur" : `${p.count ?? 0} ligne(s)`})`).join(", ")}
                  {m.meta ? ` · ${m.meta.secondes} s · ${m.meta.tokens} tokens` : ""}
                </summary>
                {m.preuves!.map((p, j) => (
                  <div key={j}>
                    <strong>{p.nom}</strong> {p.source ? `— ${p.source}` : ""}
                    {p.erreur && <div className="attention">{p.erreur}</div>}
                    {p.sql && <pre>{p.sql}</pre>}
                  </div>
                ))}
              </details>
            )}
          </div>
        ))}
        {statut && <div className="statut-flux">{statut}</div>}
      </div>
      <form
        className="saisie"
        onSubmit={(e) => {
          e.preventDefault();
          void envoyer(saisie);
        }}
      >
        <textarea
          value={saisie}
          onChange={(e) => setSaisie(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void envoyer(saisie);
            }
          }}
          placeholder={actif ? "Votre demande…" : "Choisissez un persona"}
          maxLength={1000}
          disabled={!actif || enCours}
          aria-label="Votre demande"
        />
        <button type="submit" disabled={!actif || enCours || !saisie.trim()}>
          Envoyer
        </button>
      </form>
    </section>
  );
}
