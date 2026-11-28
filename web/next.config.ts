import type { NextConfig } from "next";

// En production (Vercel Services), /api/* est routé vers le service FastAPI par vercel.json.
// En local, `npm run dev` relaie /api/* vers uvicorn (port 8000) : le navigateur ne parle qu'à une seule origine,
// le cookie de session reste first-party et aucune clé n'est exposée au client.
const API_LOCALE = process.env.CAPVISITE_API_LOCALE ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  async rewrites() {
    if (process.env.NODE_ENV !== "development") return [];
    return [{ source: "/api/:path*", destination: `${API_LOCALE}/api/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: [{ key: "X-Robots-Tag", value: "noindex, nofollow" }] }];
  },
};

export default config;
