import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Output as standalone for Docker deployment
  // This bundles the server + node_modules into a self-contained directory
  output: 'standalone',

  // NOTE (Phase 6): NEXT_PUBLIC_WS_URL / NEXT_PUBLIC_API_URL are deliberately
  // NOT defaulted here. Next.js inlines NEXT_PUBLIC_* at build time, so baking
  // a localhost:8000 default would ship in the Docker bundle and defeat the
  // same-origin fallbacks in src/lib/constants.ts (which let the Caddy edge
  // serve /api and /ws on any host). Set them explicitly only for local dev.

  // Proxy API requests to the backend during local `npm run dev`, where the
  // dashboard runs on :3000 and the backend on :8000 with no Caddy in front.
  // Same-origin /api calls from the browser are forwarded to the backend,
  // avoiding CORS. In the Docker stack the Caddy edge routes /api directly and
  // this rewrite is never hit. (WebSocket upgrades are NOT proxied by Next.js
  // rewrites, so dev sets NEXT_PUBLIC_WS_URL explicitly — see .env.local.)
  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: 'http://localhost:8000/api/:path*',
      },
    ];
  },
};

export default nextConfig;
