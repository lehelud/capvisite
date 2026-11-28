import type { Metadata, Viewport } from "next";
import "maplibre-gl/dist/maplibre-gl.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "CapVisite — copilote de tournée (démonstration)",
  description:
    "Démonstration : entreprises réelles (Insee, Sirene), relation commerciale simulée avec une mutuelle fictive.",
  // Ne pas indexer : un moteur ne doit pas associer une vraie entreprise à un faux contrat.
  robots: { index: false, follow: false, nocache: true },
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
