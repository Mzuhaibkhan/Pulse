/**
 * Pulse Dashboard — Constants & Configuration
 *
 * Color maps, buffer sizes, and chart configuration used across all components.
 * Import individual constants rather than the whole module to enable tree-shaking.
 */

import { HealthState } from './types';

// ── Rolling Buffer Configuration ─────────────────────────────────────────────

/** Max metric points kept in memory per container: 200 × 3s = 10 minutes */
export const MAX_METRIC_BUFFER_SIZE = 200;

/** Points visible in chart window: ~5 minutes */
export const CHART_VISIBLE_POINTS = 100;

/** Max action feed entries kept in memory */
export const MAX_ACTIONS = 500;

// ── ML State → Color Mappings ────────────────────────────────────────────────

/**
 * Hex colors for Recharts lines and React Flow edges.
 * Matches the Pulse design token palette.
 */
export const STATE_COLORS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         '#a6e3a1',  // pulse-healthy  — green
  [HealthState.TRANSIENT_SPIKE]: '#f9e2af',  // pulse-transient — amber
  [HealthState.IMPENDING_CRASH]: '#e94560',  // pulse-danger    — red
};

/**
 * Tailwind background classes for state-colored elements.
 * Used on badges, cards, and highlight borders.
 */
export const STATE_BG_CLASSES: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'bg-pulse-healthy/20 text-pulse-healthy border-pulse-healthy/30',
  [HealthState.TRANSIENT_SPIKE]: 'bg-pulse-transient/20 text-pulse-transient border-pulse-transient/30',
  [HealthState.IMPENDING_CRASH]: 'bg-pulse-danger/20 text-pulse-danger border-pulse-danger/30',
};

/**
 * CSS class names (defined in globals.css) for status dots with glows.
 * Used in FleetOverview cards, topology nodes, and StatusBadge.
 */
export const STATE_DOT_CLASSES: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'status-dot status-dot-healthy',
  [HealthState.TRANSIENT_SPIKE]: 'status-dot status-dot-transient',
  [HealthState.IMPENDING_CRASH]: 'status-dot status-dot-danger',
};

/**
 * Human-readable labels for each health state.
 * Displayed in badges, tooltips, and the action feed.
 */
export const STATE_LABELS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'Healthy',
  [HealthState.TRANSIENT_SPIKE]: 'Transient Spike',
  [HealthState.IMPENDING_CRASH]: 'Impending Crash',
};

/** Emoji indicators for quick visual scanning in the header fleet summary */
export const STATE_ICONS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         '🟢',
  [HealthState.TRANSIENT_SPIKE]: '🟡',
  [HealthState.IMPENDING_CRASH]: '🔴',
};

// ── Environment Tag Colors ───────────────────────────────────────────────────

/**
 * Tailwind classes for pipeline environment badges.
 * production = red (high stakes), staging = amber (caution), development = blue (safe)
 */
export const ENV_COLORS: Record<string, string> = {
  production:  'bg-pulse-danger/15 text-pulse-danger border border-pulse-danger/30',
  staging:     'bg-pulse-transient/15 text-pulse-transient border border-pulse-transient/30',
  development: 'bg-pulse-blue/15 text-pulse-blue border border-pulse-blue/30',
};

// ── Action Result Colors ─────────────────────────────────────────────────────

/**
 * Tailwind left-border classes for action feed entries.
 * Provides at-a-glance result status without reading the text.
 */
export const ACTION_RESULT_COLORS: Record<string, string> = {
  success:    'border-l-4 border-pulse-healthy',
  failed:     'border-l-4 border-pulse-danger',
  suppressed: 'border-l-4 border-pulse-transient',
  cooldown:   'border-l-4 border-pulse-muted',
};

// ── Chart Colors ─────────────────────────────────────────────────────────────

/**
 * Hex colors for Recharts AreaChart/LineChart series.
 * Color-coded by metric type for consistent identification.
 */
export const CHART_COLORS = {
  cpu:        '#e94560',   // Pulse brand red — CPU is the primary stress indicator
  memory:     '#89b4fa',   // Blue — memory (calmer than CPU)
  network_rx: '#a6e3a1',   // Green — inbound traffic
  network_tx: '#cba6f7',   // Lavender — outbound traffic
} as const;

// ── WebSocket Configuration ──────────────────────────────────────────────────

export const WS_URL =
  process.env.NEXT_PUBLIC_WS_URL ?? 'ws://localhost:8000/ws';

export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000/api';

/** Maximum reconnect delay in ms (30 seconds) */
export const WS_MAX_RETRY_DELAY_MS = 30_000;
