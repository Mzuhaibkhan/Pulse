// ══════════════════════════════════════════════════════════════
// Pulse Dashboard — Constants & Configuration
// Color maps, buffer sizes, chart config, URL constants
// ══════════════════════════════════════════════════════════════

import { HealthState } from './types';

// ── WebSocket & API URLs ──

export const WS_URL = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000/ws';
export const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api';

// ── Health State → Hex Color (for Recharts strokes, React Flow edges) ──

export const STATE_COLORS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         '#a6e3a1',  // green
  [HealthState.TRANSIENT_SPIKE]: '#f9e2af',  // amber
  [HealthState.IMPENDING_CRASH]: '#e94560',  // red
};

// ── Health State → CSS Class (for background coloring) ──

export const STATE_BG_CLASSES: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'bg-green-400/10 text-green-400',
  [HealthState.TRANSIENT_SPIKE]: 'bg-amber-300/10 text-amber-300',
  [HealthState.IMPENDING_CRASH]: 'bg-rose-500/10 text-rose-500',
};

// ── Health State → Status Dot CSS Class ──

export const STATE_DOT_CLASSES: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'status-dot-healthy',
  [HealthState.TRANSIENT_SPIKE]: 'status-dot-transient',
  [HealthState.IMPENDING_CRASH]: 'status-dot-danger',
};

// ── Health State → Human-Readable Label ──

export const STATE_LABELS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'Healthy',
  [HealthState.TRANSIENT_SPIKE]: 'Transient Spike',
  [HealthState.IMPENDING_CRASH]: 'Impending Crash',
};

// ── Health State → Emoji Icon ──

export const STATE_ICONS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         '🟢',
  [HealthState.TRANSIENT_SPIKE]: '🟡',
  [HealthState.IMPENDING_CRASH]: '🔴',
};

// ── Environment → Tag CSS Class ──

export const ENV_COLORS: Record<string, string> = {
  production:  'env-tag-production',
  staging:     'env-tag-staging',
  development: 'env-tag-development',
};

// ── Action Result → CSS Classes ──

export const ACTION_RESULT_COLORS: Record<string, string> = {
  success:    'border-l-4 border-l-green-400 bg-green-400/5',
  failed:     'border-l-4 border-l-rose-500 bg-rose-500/5',
  suppressed: 'border-l-4 border-l-amber-300 bg-amber-300/5',
};

export const ACTION_RESULT_LABELS: Record<string, string> = {
  success:    'Success',
  failed:     'Failed',
  suppressed: 'Suppressed',
};

// ── Rolling Buffer Configuration ──

/**
 * Maximum number of metric data points stored per container.
 * 200 points × 3s interval = 10 minutes of history.
 */
export const MAX_METRIC_BUFFER_SIZE = 200;

/**
 * Number of most-recent points rendered in the charts.
 * 100 points × 3s interval = ~5 minute visible window.
 */
export const CHART_VISIBLE_POINTS = 100;

/**
 * Maximum number of action events stored in the feed.
 */
export const MAX_ACTIONS = 500;

// ── Chart Colors ──

export const CHART_COLORS = {
  cpu:        '#e94560',    // Pulse brand red
  memory:     '#89b4fa',    // Blue
  network_rx: '#a6e3a1',    // Green
  network_tx: '#cba6f7',    // Purple/lavender
};

// ── Recharts dark tooltip styles ──

export const CHART_TOOLTIP_STYLE = {
  contentStyle: {
    background: '#16213e',
    border: '1px solid rgba(255,255,255,0.1)',
    borderRadius: '8px',
    color: '#cdd6f4',
    fontSize: '12px',
  },
  labelStyle: { color: '#a6adc8' },
};

// ── Recharts axis styles ──

export const CHART_AXIS_STYLE = {
  stroke: '#585b70',
  fontSize: 11,
  tick: { fill: '#585b70' },
};
