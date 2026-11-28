"use client";

import { setWorkerUrl } from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import Map, {
  Layer,
  Marker,
  NavigationControl,
  Popup,
  Source,
  type MapLayerMouseEvent,
  type MapRef,
} from "react-map-gl/maplibre";
import { COULEURS_STATUT } from "@/lib/format";
import type { ChargeAffaires, CompteCarte, LigneResultat } from "@/lib/types";
import { FicheEntreprise } from "./FicheEntreprise";

// Fond vectoriel libre (OpenFreeMap, données OpenStreetMap) : attribution affichée par la carte.
const STYLE = "https://tiles.openfreemap.org/styles/liberty";

// Worker MapLibre servi depuis public/ (copié par scripts/copier-maplibre.mjs au postinstall).
setWorkerUrl("/maplibre/maplibre-gl-worker.mjs");

interface Props {
  ca: ChargeAffaires | null;
  comptes: CompteCarte[];
  resultats: LigneResultat[];
  selection: string | null;
  surSelection: (siren: string | null) => void;
}

export default function Carte({ ca, comptes, resultats, selection, surSelection }: Props) {
  const carte = useRef<MapRef>(null);
  const [curseur, setCurseur] = useState("");

  const sirensResultats = useMemo(() => new Set(resultats.map((r) => r.siren).filter(Boolean)), [resultats]);

  const geojson = useMemo(
    () => ({
      type: "FeatureCollection" as const,
      features: comptes.map((c) => ({
        type: "Feature" as const,
        geometry: { type: "Point" as const, coordinates: [c.lon, c.lat] },
        properties: {
          siren: c.siren,
          statut: c.statut,
          nom: c.raison_sociale,
          resultat: sirensResultats.has(c.siren) ? 1 : 0,
        },
      })),
    }),
    [comptes, sirensResultats],
  );

  // Cadrage : sur les résultats de la dernière recherche s'il y en a, sinon sur tout le portefeuille.
  useEffect(() => {
    const pts = (resultats.length ? resultats : comptes)
      .filter((p) => typeof p.lat === "number" && typeof p.lon === "number")
      .map((p) => [p.lon as number, p.lat as number]);
    if (ca) pts.push([ca.agence_lon, ca.agence_lat]);
    if (!pts.length || !carte.current) return;
    const lons = pts.map((p) => p[0]);
    const lats = pts.map((p) => p[1]);
    carte.current.fitBounds(
      [
        [Math.min(...lons), Math.min(...lats)],
        [Math.max(...lons), Math.max(...lats)],
      ],
      { padding: 50, maxZoom: 12, duration: 600 },
    );
  }, [comptes, resultats, ca]);

  const selectionne = selection ? comptes.find((c) => c.siren === selection) : undefined;

  function clic(e: MapLayerMouseEvent) {
    const f = e.features?.[0];
    surSelection(f ? String(f.properties?.siren) : null);
  }

  return (
    <div className="carte">
      <Map
        ref={carte}
        initialViewState={{ longitude: -3.3, latitude: 47.9, zoom: 7.5 }}
        mapStyle={STYLE}
        interactiveLayerIds={["comptes"]}
        onClick={clic}
        onMouseEnter={() => setCurseur("pointer")}
        onMouseLeave={() => setCurseur("")}
        cursor={curseur}
        style={{ width: "100%", height: "100%" }}
      >
        <NavigationControl position="top-right" />
        <Source id="portefeuille" type="geojson" data={geojson}>
          <Layer
            id="resultats-halo"
            type="circle"
            filter={["==", ["get", "resultat"], 1]}
            paint={{ "circle-radius": 10, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#111", "circle-stroke-width": 2.5 }}
          />
          <Layer
            id="comptes"
            type="circle"
            paint={{
              "circle-radius": ["case", ["==", ["get", "resultat"], 1], 6.5, 4.5],
              "circle-color": [
                "match",
                ["get", "statut"],
                "client", COULEURS_STATUT.client,
                "prospect", COULEURS_STATUT.prospect,
                "ancien_client", COULEURS_STATUT.ancien_client,
                "#999",
              ],
              "circle-opacity": resultats.length ? ["case", ["==", ["get", "resultat"], 1], 1, 0.35] : 0.9,
              "circle-stroke-color": "#fff",
              "circle-stroke-width": 1,
            }}
          />
        </Source>

        {ca && (
          <Marker longitude={ca.agence_lon} latitude={ca.agence_lat} anchor="bottom">
            <span className="agence" title={ca.agence} role="img" aria-label={ca.agence}>
              🏠
            </span>
          </Marker>
        )}

        {selectionne && (
          <Popup
            longitude={selectionne.lon}
            latitude={selectionne.lat}
            anchor="bottom"
            onClose={() => surSelection(null)}
            closeOnClick={false}
            maxWidth="340px"
          >
            <FicheEntreprise siren={selectionne.siren} />
          </Popup>
        )}
      </Map>

      <div className="legende">
        <span><i style={{ background: COULEURS_STATUT.client }} />Client</span>
        <span><i style={{ background: COULEURS_STATUT.prospect }} />Prospect</span>
        <span><i style={{ background: COULEURS_STATUT.ancien_client }} />Ancien client</span>
        {resultats.length > 0 && <span className="surligne"><i />Résultat de la recherche</span>}
        <span>🏠 Agence</span>
      </div>
    </div>
  );
}
