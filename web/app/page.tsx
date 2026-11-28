"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useState } from "react";
import { api, ErreurApi } from "@/lib/api";
import type { ChargeAffaires, CompteCarte, LigneResultat, Persona, Sante } from "@/lib/types";
import { Chat } from "./components/Chat";
import { FeuilleDeRoute } from "./components/FeuilleDeRoute";

// MapLibre manipule le DOM et WebGL : rendu côté navigateur uniquement.
const Carte = dynamic(() => import("./components/Carte"), {
  ssr: false,
  loading: () => <div className="vide">Chargement de la carte…</div>,
});

const BANDEAU = "Démonstration — entreprises réelles (Insee, Sirene), relation commerciale simulée";
type Onglet = "chat" | "carte" | "feuille";

export default function Page() {
  const [sante, setSante] = useState<Sante | null>(null);
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [ca, setCa] = useState<ChargeAffaires | null>(null);
  const [source, setSource] = useState<string>("");
  const [comptes, setComptes] = useState<CompteCarte[]>([]);
  const [resultats, setResultats] = useState<LigneResultat[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [selection, setSelection] = useState<string | null>(null);
  const [onglet, setOnglet] = useState<Onglet>("chat");
  const [erreur, setErreur] = useState<string | null>(null);
  const [cleChat, setCleChat] = useState(0);

  const chargerSession = useCallback(async () => {
    try {
      const moi = await api.moi();
      setCa(moi.ca);
      setSource(moi.source);
      const p = await api.portefeuille();
      setComptes(p.comptes);
      setErreur(null);
    } catch (e) {
      if (e instanceof ErreurApi && e.statut === 401) {
        setCa(null);
        setComptes([]);
      } else {
        setErreur((e as Error).message);
      }
    }
  }, []);

  useEffect(() => {
    api.sante().then(setSante).catch(() => setSante(null));
    api.personas().then(setPersonas).catch((e: Error) => setErreur(e.message));
    void chargerSession();
  }, [chargerSession]);

  async function choisir(id_ca: string) {
    if (!id_ca) return;
    try {
      await api.choisirPersona(id_ca);
      setResultats([]);
      setTotal(null);
      setSelection(null);
      setCleChat((k) => k + 1); // nouvelle conversation pour le nouveau persona
      await chargerSession();
    } catch (e) {
      setErreur((e as Error).message);
    }
  }

  const surResultats = useCallback((lignes: LigneResultat[], n: number | null) => {
    setResultats(lignes);
    setTotal(n);
    setSelection(null);
  }, []);

  const surSelection = useCallback((siren: string | null) => {
    setSelection(siren);
    if (siren) setOnglet((o) => (o === "feuille" ? "carte" : o));
  }, []);

  const baseOk = sante?.base === "ok";

  return (
    <div className="app">
      <div className="bandeau" role="note">
        {BANDEAU}. Mutuelle Exemplia, chargés d&apos;affaires, contrats et comptes rendus sont fictifs.
        {source ? ` Source des entreprises : ${source}.` : ""}
      </div>

      <header className="entete">
        <h1>
          Cap<span>Visite</span>
        </h1>
        <span className="sous-titre">Copilote de tournée du chargé d&apos;affaires</span>
        <div className="droite">
          <span className={`etat${erreur || (sante && !baseOk) ? " ko" : ""}`} role="status">
            {erreur ?? (sante ? (baseOk ? `LLM : ${sante.llm_modele}` : `Base : ${sante.base}`) : "Connexion…")}
          </span>
          <label>
            Je suis…{" "}
            <select value={ca?.id_ca ?? ""} onChange={(e) => void choisir(e.target.value)} aria-label="Choisir un persona">
              <option value="">— choisir —</option>
              {personas.map((p) => (
                <option key={p.id_ca} value={p.id_ca}>
                  {p.prenom} {p.nom} ({p.agence.replace("Agence Exemplia ", "")}, {p.departements.join("/")})
                </option>
              ))}
            </select>
          </label>
        </div>
      </header>

      <nav className="onglets" aria-label="Vues">
        {(["chat", "carte", "feuille"] as Onglet[]).map((o) => (
          <button key={o} className={onglet === o ? "actif" : ""} onClick={() => setOnglet(o)}>
            {o === "chat" ? "Chat" : o === "carte" ? "Carte" : "Feuille de route"}
          </button>
        ))}
      </nav>

      <main className="corps">
        <div className={onglet === "chat" ? "" : "masque-mobile"} style={{ display: "contents" }}>
          <Chat key={cleChat} actif={Boolean(ca)} surResultats={surResultats} />
        </div>
        <div className={`colonne-droite${onglet === "chat" ? " masque-mobile" : ""}`}>
          <div className={onglet === "feuille" ? "masque-mobile" : ""} style={{ minHeight: 0, display: "grid" }}>
            <Carte ca={ca} comptes={comptes} resultats={resultats} selection={selection} surSelection={surSelection} />
          </div>
          <div className={onglet === "carte" ? "masque-mobile" : ""} style={{ minHeight: 0, display: "grid" }}>
            <FeuilleDeRoute resultats={resultats} total={total} selection={selection} surSelection={surSelection} />
          </div>
        </div>
      </main>
    </div>
  );
}
