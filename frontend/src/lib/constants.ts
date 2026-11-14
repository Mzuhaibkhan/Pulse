/**
 * Pulse Dashboard — Constants & Configuration
 * Polite Chaos Aesthetic & Design System
 *
 * Color maps, buffer sizes, and chart configuration used across all components.
 * Embodying the Polite Chaos palette:
 *   Base 400 (#1a1614 soot), Base 100 (#e3e3db bone), Base 500 (#ff6e14 safety orange)
 */

import { HealthState } from './types';

// ── Rolling Buffer Configuration ─────────────────────────────────────────────

/** Max metric points kept in memory per container: 200 × 3s = 10 minutes */
export const MAX_METRIC_BUFFER_SIZE = 200;

/** Points visible in chart window: ~5 minutes */
export const CHART_VISIBLE_POINTS = 100;

/** Max action feed entries kept in memory */
export const MAX_ACTIONS = 500;

// ── ML State → Color Mappings (Polite Chaos Palette) ─────────────────────────

/**
 * Hex colors for Recharts lines and React Flow edges.
 * Matches the Polite Chaos palette:
 * - Healthy:   #34d399 (vibrant emerald)
 * - Transient: #fbbf24 (warm amber)
 * - Danger:    #ff6e14 (Polite Chaos signature safety neon orange)
 */
export const STATE_COLORS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         '#34d399',  // Emerald / calm
  [HealthState.TRANSIENT_SPIKE]: '#fbbf24',  // Amber / caution
  [HealthState.IMPENDING_CRASH]: '#ff6e14',  // Polite Chaos safety neon orange
};

/**
 * Tailwind background classes for state-colored elements.
 */
export const STATE_BG_CLASSES: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
  [HealthState.TRANSIENT_SPIKE]: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
  [HealthState.IMPENDING_CRASH]: 'bg-[#ff6e14]/20 text-[#ff6e14] border-[#ff6e14]/40',
};

/**
 * CSS class names for status dots with glows.
 */
export const STATE_DOT_CLASSES: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'status-dot status-dot-healthy',
  [HealthState.TRANSIENT_SPIKE]: 'status-dot status-dot-transient',
  [HealthState.IMPENDING_CRASH]: 'status-dot status-dot-danger',
};

/**
 * Human-readable labels for each health state.
 */
export const STATE_LABELS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'Optimal',
  [HealthState.TRANSIENT_SPIKE]: 'Transient Spike',
  [HealthState.IMPENDING_CRASH]: 'Impending Crash',
};

/** Emoji / symbol indicators for header fleet summary */
export const STATE_ICONS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         '🟢',
  [HealthState.TRANSIENT_SPIKE]: '🟡',
  [HealthState.IMPENDING_CRASH]: '🔴',
};

// ── Environment Tag Colors ───────────────────────────────────────────────────

export const ENV_COLORS: Record<string, string> = {
  production:  'bg-[#ff6e14]/15 text-[#ff6e14] border border-[#ff6e14]/30',
  staging:     'bg-amber-500/15 text-amber-400 border border-amber-500/30',
  development: 'bg-[#2f72a9]/20 text-[#60a5fa] border border-[#2f72a9]/40',
};

// ── Action Result Colors ─────────────────────────────────────────────────────

export const ACTION_RESULT_COLORS: Record<string, string> = {
  success:    'border-l-2 border-[#34d399]',
  failed:     'border-l-2 border-[#ff6e14]',
  suppressed: 'border-l-2 border-[#fbbf24]',
  cooldown:   'border-l-2 border-[#8c7e77]',
};

// ── Chart Colors (Polite Chaos High-Contrast Telemetry) ───────────────────────

export const CHART_COLORS = {
  cpu:        '#ff6e14',   // Signature safety orange (primary stress / crash indicator)
  memory:     '#2f72a9',   // Polite Chaos slate cobalt
  network_rx: '#34d399',   // Neon emerald inbound
  network_tx: '#a855f7',   // Electric purple outbound
} as const;

// ── Backend URLs (Phase 6: same-origin behind the Caddy edge) ────────────────
//
// In the Docker stack the dashboard is served by Caddy on :80, which routes
// /api and /ws to the backend. The browser therefore talks to its OWN origin
// and needs no hardcoded host. These values run in the browser (NEXT_PUBLIC_*
// is inlined at build time), so `window` is available wherever they are used;
// the localhost fallbacks cover SSR/prerender, where no socket is ever opened.
//
// Local dev (`npm run dev`, backend on :8000, no Caddy) sets both variables
// explicitly in .env.local to bypass same-origin and hit the backend directly.

/**
 * Resolve the WebSocket URL.
 *
 * The WebSocket constructor requires an absolute ws://|wss:// URL, so a
 * relative path cannot be used here the way API_URL does. When no explicit
 * override is set, derive the URL from the page's own origin — which keeps it
 * correct on any host and upgrades to wss:// automatically once TLS lands.
 */
function resolveWsUrl(): string {
  const explicit = process.env.NEXT_PUBLIC_WS_URL;
  if (explicit) return explicit;
  if (typeof window !== 'undefined') {
    const scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${scheme}//${window.location.host}/ws`;
  }
  return 'ws://localhost:8000/ws';
}

export const WS_URL = resolveWsUrl();

/** REST base URL. Same-origin `/api` in production; overridable for local dev. */
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? '/api';

/** Maximum reconnect delay in ms (30 seconds) */
export const WS_MAX_RETRY_DELAY_MS = 30_000;
