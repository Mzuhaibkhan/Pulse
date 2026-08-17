# Layer 4 — Management Console (The Face): Implementation Plan

> **Scope:** Next.js React dashboard, Tailwind CSS design system, WebSocket real-time client, Zustand state management, React Flow topology graph, Recharts live charts, Fleet Overview grid, Action Feed
> **Target Directory:** `c:\Github\Pulse\Pulse\frontend\`

---

## Background & Objective

Layer 4 is the operational face of Pulse — a real-time control room where engineers see the health of every pipeline, every container, and every autonomous action at a glance. It is a **zero-polling** architecture: all data is pushed from the backend via WebSocket, so the dashboard is always live with no page refresh or client-side HTTP polling.

**The dashboard delivers 4 primary views:**

| View | Technology | What It Shows |
|---|---|---|
| **Fleet Overview Grid** | React + CSS Grid | Pipeline cards — name, environment tag, container count, aggregate health |
| **Interactive Topology** | React Flow | Directed graph: pipelines → containers, nodes colour-coded by ML state (🟢/🟡/🔴) |
| **Live Metric Charts** | Recharts | Per-container time-series: CPU, memory, network — auto-updating every 3 seconds |
| **Action Feed** | Virtualized scrolling list | Timestamped log of every autonomous action — confidence, pipeline, container, result |

**Data layer:**

| Component | Technology | Purpose |
|---|---|---|
| **WebSocket Client** | Native WebSocket + custom hook | Persistent connection to `ws://backend:8000/ws` |
| **State Manager** | Zustand | High-velocity data handling — rolling buffer, fleet aggregation |
| **Client-Side Cache** | Zustand store | Rolling metric buffer per container (last 200 points = ~10 min at 3s intervals) |

---

## User Review Required

> [!IMPORTANT]
> **Tailwind CSS Version:** The architecture specifies Tailwind CSS for styling. This plan uses **Tailwind CSS v3** (bundled with `create-next-app`). The user explicitly requested Tailwind in the architecture doc, so we're proceeding with it. Confirm if you'd prefer Tailwind v4 instead.

> [!IMPORTANT]
> **Next.js App Router:** This plan uses the **App Router** (`app/` directory), not the legacy Pages Router. This is the modern Next.js approach and supports React Server Components, layouts, and loading states natively.

> [!WARNING]
> **WebSocket URL:** The dashboard connects to `ws://localhost:8000/ws` in development. In production (Docker Compose), this will be `ws://pulse-backend:8000/ws`. This is configurable via the `NEXT_PUBLIC_WS_URL` environment variable.

---

## Open Questions

> [!IMPORTANT]
> **Q1:** The architecture shows 4 main views. Should these be presented as tabs within a single page, or as separate routes (e.g., `/fleet`, `/topology`, `/charts`, `/actions`) with sidebar navigation?

> [!IMPORTANT]
> **Q2:** Should the dashboard support dark mode only (matching the architecture's dark color scheme), or include a light/dark toggle?

> [!IMPORTANT]
> **Q3:** For the Fleet Overview cards, should clicking a pipeline card navigate to a dedicated detail page, or open an expandable panel/drawer on the same page?

> [!IMPORTANT]
> **Q4:** The Action Feed can potentially grow very large. Should we implement virtual scrolling (only render visible items) from the start, or use simple CSS overflow-y scroll for the initial version?

---

## Proposed Changes

This plan is broken into **9 phases**, building from the project foundation up to the complete polished dashboard.

---

### Phase 1: Next.js Project Scaffolding

Initialize the Next.js project with all dependencies.

---

#### Setup Command

```bash
cd c:\Github\Pulse\Pulse\frontend
npx -y create-next-app@latest ./ \
  --typescript \
  --tailwind \
  --eslint \
  --app \
  --src-dir \
  --import-alias "@/*" \
  --no-turbopack
```

This creates the Next.js project with:
- TypeScript enabled
- Tailwind CSS pre-configured
- ESLint for linting
- App Router (`src/app/`)
- `@/*` import alias for clean imports

---

#### [NEW] Additional npm dependencies

```bash
npm install reactflow recharts zustand lucide-react clsx date-fns
npm install -D @types/node
```

| Package | Version | Purpose |
|---|---|---|
| `reactflow` | `^11.11` | Interactive topology graph — nodes, edges, minimap, controls |
| `recharts` | `^2.12` | Time-series charts — `AreaChart`, `LineChart`, responsive containers |
| `zustand` | `^4.5` | Lightweight state management — handles high-velocity WebSocket data |
| `lucide-react` | `^0.441` | Modern icon library — status indicators, navigation icons |
| `clsx` | `^2.1` | Conditional CSS class utility — cleaner className logic |
| `date-fns` | `^3.6` | Date formatting — `formatDistanceToNow`, `format` for timestamps |

---

#### [MODIFY] [next.config.js](file:///c:/Github/Pulse/Pulse/frontend/next.config.js)

```js
/** @type {import('next').NextConfig} */
const nextConfig = {
  // Output as standalone for Docker deployment
  output: 'standalone',

  // Environment variables exposed to the client
  env: {
    NEXT_PUBLIC_WS_URL: process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000/ws',
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api',
  },

  // Allow WebSocket connections in development
  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: 'http://localhost:8000/api/:path*',
      },
    ];
  },
};

module.exports = nextConfig;
```

---

#### Complete directory structure after scaffolding

```
frontend/
├── src/
│   ├── app/
│   │   ├── layout.tsx                  # Root layout (dark theme, fonts, nav)
│   │   ├── page.tsx                    # Main dashboard page
│   │   ├── pipeline/
│   │   │   └── [id]/
│   │   │       └── page.tsx            # Pipeline drill-down page
│   │   └── globals.css                 # Tailwind base + custom styles
│   ├── components/
│   │   ├── FleetOverview.tsx           # Pipeline cards grid
│   │   ├── TopologyGraph.tsx           # React Flow topology
│   │   ├── MetricCharts.tsx            # Recharts live plots
│   │   ├── ActionFeed.tsx              # Scrolling audit log
│   │   ├── PipelineDetail.tsx          # Drill-down view
│   │   ├── Sidebar.tsx                 # Navigation sidebar
│   │   ├── Header.tsx                  # Top bar with connection status
│   │   ├── StatusBadge.tsx             # Health state badge (reusable)
│   │   └── ConnectionIndicator.tsx     # WebSocket connection status
│   ├── hooks/
│   │   └── useWebSocket.ts            # WebSocket connection manager
│   ├── stores/
│   │   └── fleetStore.ts              # Zustand state store
│   ├── lib/
│   │   ├── types.ts                   # TypeScript interfaces
│   │   ├── constants.ts               # Color maps, config values
│   │   └── utils.ts                   # Helper functions
│   └── styles/
│       └── topology.css               # React Flow custom node styles
├── public/
│   └── favicon.ico
├── package.json
├── tailwind.config.ts
├── tsconfig.json
├── next.config.js
├── Dockerfile
└── .env.local
```

---

#### [NEW] [.env.local](file:///c:/Github/Pulse/Pulse/frontend/.env.local)

```env
NEXT_PUBLIC_WS_URL=ws://localhost:8000/ws
NEXT_PUBLIC_API_URL=http://localhost:8000/api
```

---

### Phase 2: Design System — Tailwind Config & Global Styles

Establish the visual identity of the dashboard.

---

#### [NEW] [tailwind.config.ts](file:///c:/Github/Pulse/Pulse/frontend/tailwind.config.ts)

Custom Tailwind configuration with the Pulse design system:

```ts
import type { Config } from 'tailwindcss';

const config: Config = {
  content: [
    './src/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      // ── Pulse Color Palette (Catppuccin-inspired dark theme) ──
      colors: {
        pulse: {
          // Base backgrounds
          base:     '#1a1a2e',     // deepest background
          surface:  '#16213e',     // card backgrounds
          overlay:  '#0f3460',     // elevated surfaces
          // Accent colors
          primary:  '#e94560',     // Pulse brand red
          accent:   '#533483',     // purple accent
          // State colors (matching architecture diagram)
          healthy:  '#a6e3a1',     // 🟢 green — state 0
          transient:'#f9e2af',     // 🟡 amber — state 1
          danger:   '#e94560',     // 🔴 red   — state 2
          // Text
          text:     '#cdd6f4',     // primary text
          subtext:  '#a6adc8',     // secondary text
          muted:    '#585b70',     // muted/disabled
          // Functional
          blue:     '#89b4fa',     // info, links
          lavender: '#cba6f7',     // topology nodes
          teal:     '#94e2d5',     // success actions
        },
      },
      // ── Typography ──
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['JetBrains Mono', 'Fira Code', 'monospace'],
      },
      // ── Animations ──
      animation: {
        'pulse-glow':    'pulseGlow 2s ease-in-out infinite',
        'slide-in':      'slideIn 0.3s ease-out',
        'fade-in':       'fadeIn 0.5s ease-out',
        'status-blink':  'statusBlink 1.5s ease-in-out infinite',
      },
      keyframes: {
        pulseGlow: {
          '0%, 100%': { boxShadow: '0 0 5px rgba(233, 69, 96, 0.3)' },
          '50%':      { boxShadow: '0 0 20px rgba(233, 69, 96, 0.6)' },
        },
        slideIn: {
          '0%':   { transform: 'translateX(-10px)', opacity: '0' },
          '100%': { transform: 'translateX(0)', opacity: '1' },
        },
        fadeIn: {
          '0%':   { opacity: '0' },
          '100%': { opacity: '1' },
        },
        statusBlink: {
          '0%, 100%': { opacity: '1' },
          '50%':      { opacity: '0.4' },
        },
      },
      // ── Shadows (glassmorphism) ──
      boxShadow: {
        'glass': '0 8px 32px 0 rgba(0, 0, 0, 0.37)',
        'card':  '0 4px 16px 0 rgba(0, 0, 0, 0.25)',
        'glow-green':  '0 0 12px rgba(166, 227, 161, 0.4)',
        'glow-amber':  '0 0 12px rgba(249, 226, 175, 0.4)',
        'glow-red':    '0 0 12px rgba(233, 69, 96, 0.4)',
      },
      // ── Backdrop blur for glass effects ──
      backdropBlur: {
        'glass': '12px',
      },
    },
  },
  plugins: [],
};

export default config;
```

---

#### [NEW] [globals.css](file:///c:/Github/Pulse/Pulse/frontend/src/app/globals.css)

Base styles and custom utilities:

```css
@tailwind base;
@tailwind components;
@tailwind utilities;

/* ── Google Font: Inter ── */
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500&display=swap');

/* ── CSS Custom Properties ── */
:root {
  --pulse-base: #1a1a2e;
  --pulse-surface: #16213e;
  --pulse-overlay: #0f3460;
  --pulse-primary: #e94560;
  --pulse-healthy: #a6e3a1;
  --pulse-transient: #f9e2af;
  --pulse-danger: #e94560;
  --pulse-text: #cdd6f4;
}

/* ── Base Styles ── */
@layer base {
  body {
    @apply bg-pulse-base text-pulse-text font-sans antialiased;
    overflow-x: hidden;
  }

  /* Custom scrollbar */
  ::-webkit-scrollbar {
    width: 6px;
    height: 6px;
  }
  ::-webkit-scrollbar-track {
    @apply bg-pulse-base;
  }
  ::-webkit-scrollbar-thumb {
    @apply bg-pulse-muted rounded-full;
  }
  ::-webkit-scrollbar-thumb:hover {
    @apply bg-pulse-subtext;
  }
}

/* ── Reusable Component Styles ── */
@layer components {
  /* Glassmorphism card */
  .glass-card {
    @apply bg-pulse-surface/80 backdrop-blur-xl border border-white/5
           rounded-xl shadow-glass;
  }

  /* Status dot with glow */
  .status-dot {
    @apply w-3 h-3 rounded-full;
  }
  .status-dot-healthy {
    @apply bg-pulse-healthy shadow-glow-green;
  }
  .status-dot-transient {
    @apply bg-pulse-transient shadow-glow-amber animate-status-blink;
  }
  .status-dot-danger {
    @apply bg-pulse-danger shadow-glow-red animate-pulse-glow;
  }

  /* Pipeline card hover effect */
  .pipeline-card {
    @apply glass-card p-5 cursor-pointer
           transition-all duration-300 ease-out
           hover:border-pulse-primary/30 hover:shadow-card
           hover:translate-y-[-2px];
  }

  /* Metric value display */
  .metric-value {
    @apply font-mono text-2xl font-bold tracking-tight;
  }

  /* Tag/badge */
  .env-tag {
    @apply px-2.5 py-0.5 rounded-full text-xs font-medium uppercase tracking-wider;
  }
}

/* ── React Flow custom styles ── */
.react-flow__node {
  transition: all 0.3s ease;
}
.react-flow__node:hover {
  filter: brightness(1.15);
}
.react-flow__edge-path {
  stroke-width: 2;
}
.react-flow__minimap {
  background-color: var(--pulse-base) !important;
  border: 1px solid rgba(255,255,255,0.05) !important;
  border-radius: 8px;
}
.react-flow__controls {
  border-radius: 8px;
  overflow: hidden;
}
.react-flow__controls-button {
  background-color: var(--pulse-surface) !important;
  color: var(--pulse-text) !important;
  border-color: rgba(255,255,255,0.05) !important;
}
```

---

### Phase 3: TypeScript Types & Constants

Define all data interfaces matching the Layer 2 WebSocket message schemas.

---

#### [NEW] [types.ts](file:///c:/Github/Pulse/Pulse/frontend/src/lib/types.ts)

```ts
// ── Health States (matching ML classifier output) ──

export enum HealthState {
  HEALTHY = 0,
  TRANSIENT_SPIKE = 1,
  IMPENDING_CRASH = 2,
}

export type HealthStateLabel = 'HEALTHY' | 'TRANSIENT_SPIKE' | 'IMPENDING_CRASH';

// ── Metric Payload (from WebSocket "metric" message) ──

export interface MetricData {
  cpu_usage_pct: number;
  memory_usage_mb: number;
  memory_limit_mb: number;
  disk_read_bytes: number;
  disk_write_bytes: number;
  network_rx_bytes: number;
  network_tx_bytes: number;
  tcp_connections: number;
  packet_drops: number;
}

export interface MetricPayload {
  pipeline_id: string;
  container_id: string;
  container_name: string;
  timestamp: string;
  metrics: MetricData;
}

// ── Prediction Result (from WebSocket "prediction" message) ──

export interface PredictionResult {
  pipeline_id: string;
  container_id: string;
  container_name: string;
  state: HealthState;
  state_label: HealthStateLabel;
  confidence: number;
  features: {
    cpu_1m_avg: number;
    cpu_5m_avg: number;
    mem_30s_delta: number;
    net_rx_1m_std: number;
    cpu_mem_ratio: number;
  };
}

// ── Action Event (from WebSocket "action" message) ──

export interface ActionEvent {
  pipeline_id: string;
  container_id: string;
  container_name: string;
  timestamp: string;
  action_type: 'restart' | 'scale_up' | 'scale_down';
  confidence: number;
  prediction_state: HealthState;
  result: 'success' | 'failed' | 'suppressed';
  error_message: string | null;
  cooldown_set: boolean;
  cooldown_ttl_sec: number;
}

// ── WebSocket Message Envelope ──

export interface WSMessage {
  type: 'metric' | 'prediction' | 'action';
  data: MetricPayload | PredictionResult | ActionEvent;
  timestamp: string;
}

// ── Pipeline Registry (from REST API) ──

export interface PipelineConfig {
  pipeline_id: string;
  display_name: string;
  environment: string;
  host: string;
  port: number;
  socket_path: string;
  is_active: boolean;
}

// ── Container State (client-side aggregation) ──

export interface ContainerState {
  container_id: string;
  container_name: string;
  pipeline_id: string;
  health: HealthState;
  confidence: number;
  last_metric: MetricData | null;
  last_updated: string;
  metrics_history: MetricPoint[];  // rolling buffer
}

export interface MetricPoint {
  timestamp: string;
  cpu: number;
  memory: number;
  network_rx: number;
  network_tx: number;
}

// ── Pipeline State (client-side aggregation) ──

export interface PipelineState {
  config: PipelineConfig;
  containers: Map<string, ContainerState>;
  aggregate_health: HealthState;
  container_count: number;
  healthy_count: number;
  transient_count: number;
  danger_count: number;
}

// ── React Flow Node/Edge types ──

export interface TopologyNodeData {
  label: string;
  type: 'pipeline' | 'container';
  health: HealthState;
  environment?: string;
  container_count?: number;
  cpu?: number;
  memory?: number;
  confidence?: number;
}
```

---

#### [NEW] [constants.ts](file:///c:/Github/Pulse/Pulse/frontend/src/lib/constants.ts)

```ts
import { HealthState } from './types';

// ── WebSocket Configuration ──
export const WS_URL = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000/ws';
export const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api';

// ── Health State → Color Mapping ──
export const STATE_COLORS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         '#a6e3a1',
  [HealthState.TRANSIENT_SPIKE]: '#f9e2af',
  [HealthState.IMPENDING_CRASH]: '#e94560',
};

export const STATE_BG_CLASSES: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'bg-pulse-healthy',
  [HealthState.TRANSIENT_SPIKE]: 'bg-pulse-transient',
  [HealthState.IMPENDING_CRASH]: 'bg-pulse-danger',
};

export const STATE_DOT_CLASSES: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'status-dot-healthy',
  [HealthState.TRANSIENT_SPIKE]: 'status-dot-transient',
  [HealthState.IMPENDING_CRASH]: 'status-dot-danger',
};

export const STATE_LABELS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         'Healthy',
  [HealthState.TRANSIENT_SPIKE]: 'Transient Spike',
  [HealthState.IMPENDING_CRASH]: 'Impending Crash',
};

export const STATE_ICONS: Record<HealthState, string> = {
  [HealthState.HEALTHY]:         '🟢',
  [HealthState.TRANSIENT_SPIKE]: '🟡',
  [HealthState.IMPENDING_CRASH]: '🔴',
};

// ── Environment → Tag Color ──
export const ENV_COLORS: Record<string, string> = {
  production:  'bg-pulse-danger/20 text-pulse-danger border-pulse-danger/30',
  staging:     'bg-pulse-transient/20 text-pulse-transient border-pulse-transient/30',
  development: 'bg-pulse-blue/20 text-pulse-blue border-pulse-blue/30',
};

// ── Action Result → Color ──
export const ACTION_RESULT_COLORS: Record<string, string> = {
  success:    'border-l-pulse-healthy text-pulse-healthy',
  failed:     'border-l-pulse-danger text-pulse-danger',
  suppressed: 'border-l-pulse-transient text-pulse-transient',
};

// ── Rolling Buffer Configuration ──
export const MAX_METRIC_BUFFER_SIZE = 200;  // 200 × 3s = 10 minutes of history
export const CHART_VISIBLE_POINTS = 100;    // ~5 minutes visible window in charts

// ── Chart Colors ──
export const CHART_COLORS = {
  cpu:        '#e94560',
  memory:     '#89b4fa',
  network_rx: '#a6e3a1',
  network_tx: '#cba6f7',
};
```

---

#### [NEW] [utils.ts](file:///c:/Github/Pulse/Pulse/frontend/src/lib/utils.ts)

```ts
import { HealthState, PipelineState, ContainerState } from './types';
import { formatDistanceToNow, format } from 'date-fns';

/**
 * Compute the aggregate health for a pipeline based on its containers.
 * Worst-state-wins: if ANY container is IMPENDING_CRASH, the pipeline is red.
 */
export function aggregateHealth(containers: Map<string, ContainerState>): HealthState {
  let worst = HealthState.HEALTHY;
  for (const container of containers.values()) {
    if (container.health > worst) {
      worst = container.health;
    }
  }
  return worst;
}

/**
 * Format a metric value for display (e.g., 72.4 → "72.4%")
 */
export function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`;
}

export function formatMB(value: number): string {
  if (value >= 1024) return `${(value / 1024).toFixed(1)} GB`;
  return `${value.toFixed(0)} MB`;
}

export function formatBytes(bytes: number): string {
  if (bytes >= 1073741824) return `${(bytes / 1073741824).toFixed(1)} GB`;
  if (bytes >= 1048576) return `${(bytes / 1048576).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

/**
 * Format timestamp for display in the action feed
 */
export function formatTimestamp(iso: string): string {
  return format(new Date(iso), 'HH:mm:ss');
}

export function formatTimeAgo(iso: string): string {
  return formatDistanceToNow(new Date(iso), { addSuffix: true });
}

/**
 * Truncate container ID for display (first 12 chars)
 */
export function shortId(id: string): string {
  return id.substring(0, 12);
}
```

---

### Phase 4: WebSocket Hook — Real-Time Connection Manager

---

#### [NEW] [useWebSocket.ts](file:///c:/Github/Pulse/Pulse/frontend/src/hooks/useWebSocket.ts)

```ts
'use client';

import { useEffect, useRef, useCallback, useState } from 'react';
import { WSMessage } from '@/lib/types';
import { WS_URL } from '@/lib/constants';

export type ConnectionStatus = 'connecting' | 'connected' | 'disconnected' | 'error';

interface UseWebSocketOptions {
  /** Called for every "metric" message */
  onMetric?: (data: any) => void;
  /** Called for every "prediction" message */
  onPrediction?: (data: any) => void;
  /** Called for every "action" message */
  onAction?: (data: any) => void;
  /** Auto-reconnect on disconnect (default: true) */
  autoReconnect?: boolean;
  /** Maximum reconnect attempts (default: unlimited) */
  maxRetries?: number;
}

/**
 * Custom hook for managing the WebSocket connection to the Pulse backend.
 *
 * Features:
 * - Auto-reconnect with exponential backoff (1s → 2s → 4s → ... → 30s max)
 * - Message type routing (metric, prediction, action)
 * - Connection state tracking for UI indicators
 * - Graceful cleanup on unmount
 *
 * Architecture: All data is PUSHED from server to client.
 * Zero polling. Zero page refresh.
 */
export function useWebSocket(options: UseWebSocketOptions = {}) {
  const {
    onMetric,
    onPrediction,
    onAction,
    autoReconnect = true,
    maxRetries = Infinity,
  } = options;

  const [status, setStatus] = useState<ConnectionStatus>('disconnected');
  const [messageCount, setMessageCount] = useState(0);
  const wsRef = useRef<WebSocket | null>(null);
  const retriesRef = useRef(0);
  const retryTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  // Store callbacks in refs to avoid reconnection on callback changes
  const callbacksRef = useRef({ onMetric, onPrediction, onAction });
  callbacksRef.current = { onMetric, onPrediction, onAction };

  const connect = useCallback(() => {
    // Don't create duplicate connections
    if (wsRef.current?.readyState === WebSocket.OPEN ||
        wsRef.current?.readyState === WebSocket.CONNECTING) {
      return;
    }

    setStatus('connecting');
    console.log(`[WebSocket] Connecting to ${WS_URL}...`);

    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => {
      console.log('[WebSocket] Connected ✅');
      setStatus('connected');
      retriesRef.current = 0;  // Reset retry counter on successful connect
    };

    ws.onmessage = (event) => {
      try {
        const message: WSMessage = JSON.parse(event.data);
        setMessageCount((prev) => prev + 1);

        // Route message to appropriate handler
        switch (message.type) {
          case 'metric':
            callbacksRef.current.onMetric?.(message.data);
            break;
          case 'prediction':
            callbacksRef.current.onPrediction?.(message.data);
            break;
          case 'action':
            callbacksRef.current.onAction?.(message.data);
            break;
          default:
            console.warn('[WebSocket] Unknown message type:', message.type);
        }
      } catch (err) {
        console.error('[WebSocket] Failed to parse message:', err);
      }
    };

    ws.onerror = (err) => {
      console.error('[WebSocket] Error:', err);
      setStatus('error');
    };

    ws.onclose = (event) => {
      console.log(`[WebSocket] Disconnected (code=${event.code})`);
      setStatus('disconnected');
      wsRef.current = null;

      // Auto-reconnect with exponential backoff
      if (autoReconnect && retriesRef.current < maxRetries) {
        const delay = Math.min(1000 * Math.pow(2, retriesRef.current), 30000);
        console.log(`[WebSocket] Reconnecting in ${delay / 1000}s... `
                    + `(attempt ${retriesRef.current + 1})`);
        retriesRef.current += 1;
        retryTimeoutRef.current = setTimeout(connect, delay);
      }
    };
  }, [autoReconnect, maxRetries]);

  const disconnect = useCallback(() => {
    if (retryTimeoutRef.current) {
      clearTimeout(retryTimeoutRef.current);
    }
    if (wsRef.current) {
      wsRef.current.close(1000, 'Client disconnect');
      wsRef.current = null;
    }
    setStatus('disconnected');
    retriesRef.current = 0;
  }, []);

  // Connect on mount, disconnect on unmount
  useEffect(() => {
    connect();
    return () => disconnect();
  }, [connect, disconnect]);

  return {
    status,
    messageCount,
    connect,
    disconnect,
    isConnected: status === 'connected',
  };
}
```

---

### Phase 5: Zustand State Store — Fleet Data Management

---

#### [NEW] [fleetStore.ts](file:///c:/Github/Pulse/Pulse/frontend/src/stores/fleetStore.ts)

```ts
import { create } from 'zustand';
import {
  HealthState, MetricPayload, PredictionResult, ActionEvent,
  ContainerState, PipelineState, PipelineConfig, MetricPoint,
} from '@/lib/types';
import { MAX_METRIC_BUFFER_SIZE } from '@/lib/constants';
import { aggregateHealth } from '@/lib/utils';

interface FleetStore {
  // ── State ──
  pipelines: Map<string, PipelineState>;
  actions: ActionEvent[];
  lastUpdated: string | null;

  // ── Actions (called by WebSocket handlers) ──
  handleMetric: (payload: MetricPayload) => void;
  handlePrediction: (prediction: PredictionResult) => void;
  handleAction: (action: ActionEvent) => void;
  setPipelines: (configs: PipelineConfig[]) => void;

  // ── Selectors ──
  getPipeline: (id: string) => PipelineState | undefined;
  getContainer: (pipelineId: string, containerId: string) => ContainerState | undefined;
  getAllContainers: () => ContainerState[];
  getRecentActions: (limit?: number) => ActionEvent[];
  getFleetHealth: () => {
    total: number; healthy: number; transient: number; danger: number;
  };
}

export const useFleetStore = create<FleetStore>((set, get) => ({
  pipelines: new Map(),
  actions: [],
  lastUpdated: null,

  /**
   * Handle incoming metric from WebSocket.
   * - Ensure pipeline + container exist in state
   * - Update latest metric
   * - Append to rolling metric buffer (capped at MAX_METRIC_BUFFER_SIZE)
   */
  handleMetric: (payload: MetricPayload) => {
    set((state) => {
      const pipelines = new Map(state.pipelines);
      let pipeline = pipelines.get(payload.pipeline_id);

      // Auto-create pipeline if not registered via REST
      if (!pipeline) {
        pipeline = {
          config: {
            pipeline_id: payload.pipeline_id,
            display_name: payload.pipeline_id,
            environment: 'unknown',
            host: '', port: 0, socket_path: '', is_active: true,
          },
          containers: new Map(),
          aggregate_health: HealthState.HEALTHY,
          container_count: 0,
          healthy_count: 0,
          transient_count: 0,
          danger_count: 0,
        };
      }

      const containers = new Map(pipeline.containers);
      let container = containers.get(payload.container_id);

      if (!container) {
        container = {
          container_id: payload.container_id,
          container_name: payload.container_name,
          pipeline_id: payload.pipeline_id,
          health: HealthState.HEALTHY,
          confidence: 0,
          last_metric: null,
          last_updated: payload.timestamp,
          metrics_history: [],
        };
      }

      // Update latest metric
      container = {
        ...container,
        last_metric: payload.metrics,
        last_updated: payload.timestamp,
      };

      // Append to rolling buffer
      const newPoint: MetricPoint = {
        timestamp: payload.timestamp,
        cpu: payload.metrics.cpu_usage_pct,
        memory: payload.metrics.memory_usage_mb,
        network_rx: payload.metrics.network_rx_bytes,
        network_tx: payload.metrics.network_tx_bytes,
      };
      const history = [...container.metrics_history, newPoint];
      // Cap buffer size
      if (history.length > MAX_METRIC_BUFFER_SIZE) {
        history.splice(0, history.length - MAX_METRIC_BUFFER_SIZE);
      }
      container = { ...container, metrics_history: history };

      containers.set(payload.container_id, container);
      pipeline = {
        ...pipeline,
        containers,
        container_count: containers.size,
        aggregate_health: aggregateHealth(containers),
      };

      // Recount health states
      let healthy = 0, transient = 0, danger = 0;
      for (const c of containers.values()) {
        if (c.health === HealthState.HEALTHY) healthy++;
        else if (c.health === HealthState.TRANSIENT_SPIKE) transient++;
        else if (c.health === HealthState.IMPENDING_CRASH) danger++;
      }
      pipeline = { ...pipeline, healthy_count: healthy,
                   transient_count: transient, danger_count: danger };

      pipelines.set(payload.pipeline_id, pipeline);
      return { pipelines, lastUpdated: payload.timestamp };
    });
  },

  /**
   * Handle incoming prediction from WebSocket.
   * - Update container health state + confidence
   * - Recompute pipeline aggregate health
   */
  handlePrediction: (prediction: PredictionResult) => {
    set((state) => {
      const pipelines = new Map(state.pipelines);
      const pipeline = pipelines.get(prediction.pipeline_id);
      if (!pipeline) return state;

      const containers = new Map(pipeline.containers);
      const container = containers.get(prediction.container_id);
      if (!container) return state;

      containers.set(prediction.container_id, {
        ...container,
        health: prediction.state,
        confidence: prediction.confidence,
      });

      let healthy = 0, transient = 0, danger = 0;
      for (const c of containers.values()) {
        if (c.health === HealthState.HEALTHY) healthy++;
        else if (c.health === HealthState.TRANSIENT_SPIKE) transient++;
        else if (c.health === HealthState.IMPENDING_CRASH) danger++;
      }

      pipelines.set(prediction.pipeline_id, {
        ...pipeline,
        containers,
        aggregate_health: aggregateHealth(containers),
        healthy_count: healthy,
        transient_count: transient,
        danger_count: danger,
      });

      return { pipelines };
    });
  },

  /**
   * Handle incoming action event from WebSocket.
   * - Prepend to actions list (newest first)
   * - Cap at 500 actions to prevent memory growth
   */
  handleAction: (action: ActionEvent) => {
    set((state) => ({
      actions: [action, ...state.actions].slice(0, 500),
    }));
  },

  /**
   * Initialize pipelines from REST API response.
   */
  setPipelines: (configs: PipelineConfig[]) => {
    set((state) => {
      const pipelines = new Map(state.pipelines);
      for (const config of configs) {
        const existing = pipelines.get(config.pipeline_id);
        if (existing) {
          pipelines.set(config.pipeline_id, { ...existing, config });
        } else {
          pipelines.set(config.pipeline_id, {
            config,
            containers: new Map(),
            aggregate_health: HealthState.HEALTHY,
            container_count: 0,
            healthy_count: 0,
            transient_count: 0,
            danger_count: 0,
          });
        }
      }
      return { pipelines };
    });
  },

  // ── Selectors ──

  getPipeline: (id) => get().pipelines.get(id),

  getContainer: (pipelineId, containerId) => {
    return get().pipelines.get(pipelineId)?.containers.get(containerId);
  },

  getAllContainers: () => {
    const containers: ContainerState[] = [];
    for (const pipeline of get().pipelines.values()) {
      for (const container of pipeline.containers.values()) {
        containers.push(container);
      }
    }
    return containers;
  },

  getRecentActions: (limit = 50) => get().actions.slice(0, limit),

  getFleetHealth: () => {
    let total = 0, healthy = 0, transient = 0, danger = 0;
    for (const pipeline of get().pipelines.values()) {
      for (const container of pipeline.containers.values()) {
        total++;
        if (container.health === HealthState.HEALTHY) healthy++;
        else if (container.health === HealthState.TRANSIENT_SPIKE) transient++;
        else if (container.health === HealthState.IMPENDING_CRASH) danger++;
      }
    }
    return { total, healthy, transient, danger };
  },
}));
```

---

### Phase 6: Root Layout, Sidebar & Header

---

#### [NEW] [layout.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/app/layout.tsx)

The root application shell with dark theme, sidebar, and header:

- Import Google Font (Inter) via `next/font`
- Apply `dark` class to `<html>` for Tailwind dark mode
- Render `<Sidebar>` on the left (fixed, 64px wide — icon-only navigation)
- Render `<Header>` at the top with logo, connection indicator, fleet health summary
- Main content area fills remaining space with padding and scrolling

---

#### [NEW] [Sidebar.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/Sidebar.tsx)

Fixed left sidebar with icon navigation:

| Icon | Route | Label |
|---|---|---|
| `LayoutGrid` | `/` | Fleet Overview |
| `Network` | `#topology` | Topology Graph |
| `BarChart3` | `#charts` | Live Charts |
| `ScrollText` | `#actions` | Action Feed |

- Uses `lucide-react` icons
- Active route highlighted with `pulse-primary` accent
- Tooltip on hover showing full label
- Glassmorphism background (`glass-card`)
- Pulse logo at top with subtle glow animation

---

#### [NEW] [Header.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/Header.tsx)

Top header bar showing:

- **Left:** "Pulse" logo text + version tag
- **Center:** Fleet health summary pills — `🟢 4 Healthy` `🟡 1 Transient` `🔴 0 At-Risk`
- **Right:** `<ConnectionIndicator>` showing WebSocket status + message count

---

#### [NEW] [ConnectionIndicator.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/ConnectionIndicator.tsx)

WebSocket connection status widget:

- **Connected:** Green dot + "Live" text + messages/sec counter
- **Connecting:** Amber dot + "Connecting..." with pulse animation
- **Disconnected:** Red dot + "Offline" + retry countdown
- **Error:** Red dot + "Error" + reconnect button

---

#### [NEW] [StatusBadge.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/StatusBadge.tsx)

Reusable health state badge component:

- Displays colored dot + state label + confidence percentage
- Size variants: `sm`, `md`, `lg`
- Used in Fleet Overview cards, Topology nodes, and container tables

---

### Phase 7: Fleet Overview Grid

---

#### [NEW] [FleetOverview.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/FleetOverview.tsx)

CSS Grid of pipeline cards — the "at a glance" view:

**Each pipeline card shows:**

| Element | Data Source | Visual |
|---|---|---|
| Pipeline name | `config.display_name` | Bold text, 16px |
| Environment tag | `config.environment` | Colored pill: prod=red, staging=amber, dev=blue |
| Container count | `container_count` | "4 containers" with icon |
| Health summary | `healthy/transient/danger_count` | 3 mini colored bars |
| Aggregate status | `aggregate_health` | Large colored dot with glow |
| Worst container | highest `health` value | Name + state label |
| Last updated | `lastUpdated` | "3 seconds ago" via `date-fns` |

**Card interactions:**
- Hover: subtle lift (`translateY(-2px)`) + border glow
- Click: navigates to `/pipeline/[id]` drill-down page
- Danger state: persistent red glow animation (`animate-pulse-glow`)

**Grid layout:**
- `grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4`
- `gap-4` spacing
- Cards appear with `animate-fade-in` stagger on mount

---

### Phase 8: Interactive Topology Graph

---

#### [NEW] [TopologyGraph.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/TopologyGraph.tsx)

React Flow directed graph visualization:

**Node types:**

| Node Type | Shape | Content | Size |
|---|---|---|---|
| **Pipeline Node** | Rounded rectangle | Pipeline name + environment tag + container count | 200×80 px |
| **Container Node** | Rounded rectangle | Container name + CPU% + Memory + state dot | 180×70 px |

**Node coloring (live, from ML predictions):**

| State | Node Background | Border | Glow |
|---|---|---|---|
| 🟢 HEALTHY | `#16213e` | `#a6e3a1` (green) | `shadow-glow-green` |
| 🟡 TRANSIENT | `#16213e` | `#f9e2af` (amber) | `shadow-glow-amber` |
| 🔴 IMPENDING_CRASH | `#1a1a2e` | `#e94560` (red) | `shadow-glow-red` + `animate-pulse-glow` |

**Edges:**
- Pipeline → Container: animated dashed edges
- Edge color matches the container's health state
- Animated stroke-dashoffset for "data flowing" effect

**Layout:**
- Automatic layout: pipeline nodes on the left, container nodes on the right
- Horizontal direction: `LR` (left to right)
- Nodes positioned programmatically based on pipeline/container count

**Controls:**
- React Flow `<MiniMap>` in bottom-right corner (dark themed)
- React Flow `<Controls>` zoom/fit buttons (dark themed)
- Click on container node → highlights it and opens detail panel below

**Custom node components:**
- `PipelineNode`: renders the pipeline card with environment tag
- `ContainerNode`: renders the container card with live CPU/memory readouts and health dot

---

#### [NEW] [topology.css](file:///c:/Github/Pulse/Pulse/frontend/src/styles/topology.css)

Custom React Flow node styles:

```css
/* Pipeline node */
.pulse-pipeline-node {
  background: linear-gradient(135deg, #16213e 0%, #0f3460 100%);
  border: 2px solid rgba(255,255,255,0.1);
  border-radius: 12px;
  padding: 12px 16px;
  min-width: 200px;
  transition: all 0.3s ease;
}

/* Container node — state variants */
.pulse-container-node { /* base */ }
.pulse-container-node[data-state="0"] { border-color: #a6e3a1; }
.pulse-container-node[data-state="1"] { border-color: #f9e2af; }
.pulse-container-node[data-state="2"] {
  border-color: #e94560;
  animation: pulseGlow 2s ease-in-out infinite;
}

/* Animated edges */
.react-flow__edge-path {
  stroke-dasharray: 5;
  animation: flowDash 1s linear infinite;
}
@keyframes flowDash {
  to { stroke-dashoffset: -10; }
}
```

---

### Phase 9: Live Charts, Action Feed, Pipeline Detail & Main Page

---

#### [NEW] [MetricCharts.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/MetricCharts.tsx)

Real-time Recharts time-series visualization:

**3 stacked charts:**

| Chart | Data Source | Color | Y-Axis |
|---|---|---|---|
| **CPU Utilization** | `metrics_history[].cpu` | `#e94560` (red gradient) | 0–100% |
| **Memory Usage** | `metrics_history[].memory` | `#89b4fa` (blue gradient) | 0–max MB |
| **Network I/O** | `metrics_history[].network_rx/tx` | `#a6e3a1` / `#cba6f7` (green/purple) | Auto-scale |

**Chart features:**
- `<ResponsiveContainer>` for responsive sizing
- `<AreaChart>` with gradient fill for premium aesthetic
- `<Tooltip>` with dark theme showing exact values on hover
- X-axis: timestamps formatted as `HH:mm:ss`
- Y-axis: auto-scaled with formatted labels (%, MB, KB/s)
- Grid lines: subtle `rgba(255,255,255,0.05)` for dark theme
- Data: last `CHART_VISIBLE_POINTS` (100 points = ~5 minutes)
- Auto-scrolling: chart automatically advances as new data arrives
- **Health state bands:** background color changes based on current prediction state

**Props:**
- `containerId: string` — which container to chart
- `pipelineId: string` — which pipeline

---

#### [NEW] [ActionFeed.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/ActionFeed.tsx)

Scrolling, timestamped audit log of autonomous actions:

**Each action card shows:**

| Element | Data | Visual |
|---|---|---|
| Timestamp | `action.timestamp` | `HH:mm:ss` in mono font |
| Action type | `action.action_type` | Icon + label (restart ↻, scale ↕) |
| Pipeline | `action.pipeline_id` | Pipeline name text |
| Container | `action.container_name` | Container name in mono font |
| Result | `action.result` | Colored badge: ✅ success / ❌ failed / ⏸ suppressed |
| Confidence | `action.confidence` | Small progress bar (0–100%) |
| Error | `action.error_message` | Red text (only if failed/suppressed) |

**Card styling by result:**
- `success`: left border green, subtle green background tint
- `failed`: left border red, subtle red background tint
- `suppressed`: left border amber, subtle amber background tint

**Feed behavior:**
- Newest actions appear at top with `animate-slide-in`
- Auto-scroll to top on new action (with option to "pin" scroll position)
- Empty state: "No actions yet — the fleet is calm ☁️"
- Maximum 500 actions in memory (capped in Zustand store)

---

#### [NEW] [PipelineDetail.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/PipelineDetail.tsx)

Drill-down view for a specific pipeline:

**Sections:**

1. **Pipeline header:** Name, environment, host, status, container count
2. **Container table:** All containers with columns — Name, Health State, CPU, Memory, Last Updated, Cooldown Status
3. **Selected container charts:** `<MetricCharts>` for the clicked container
4. **Pipeline actions:** `<ActionFeed>` filtered to this pipeline only

**Used by:** `/pipeline/[id]/page.tsx` dynamic route

---

#### [NEW] [page.tsx (pipeline detail)](file:///c:/Github/Pulse/Pulse/frontend/src/app/pipeline/[id]/page.tsx)

Dynamic route for pipeline drill-down:

```tsx
// Reads pipeline_id from URL params
// Fetches pipeline state from Zustand store
// Renders <PipelineDetail pipelineId={id} />
// Back button returns to main dashboard
```

---

#### [NEW] [page.tsx (main dashboard)](file:///c:/Github/Pulse/Pulse/frontend/src/app/page.tsx)

The main dashboard page — assembles all components:

```tsx
'use client';

// This is the main orchestrator component that:
// 1. Initializes the WebSocket connection via useWebSocket()
// 2. Wires WebSocket callbacks to Zustand store actions
// 3. Fetches initial pipeline list from REST API on mount
// 4. Renders the 4-section dashboard layout

// LAYOUT:
// ┌──────────────────────────────────────────────────────┐
// │                    <Header>                           │
// ├──────────────────────────────────────────────────────┤
// │                                                      │
// │             <FleetOverview>                           │
// │   (Grid of pipeline cards — full width)              │
// │                                                      │
// ├──────────────────────────────────────────────────────┤
// │                                                      │
// │  ┌────────────────────────┬─────────────────────┐    │
// │  │                        │                     │    │
// │  │  <TopologyGraph>       │  <MetricCharts>     │    │
// │  │  (React Flow — 60%)    │  (Recharts — 40%)   │    │
// │  │                        │                     │    │
// │  └────────────────────────┴─────────────────────┘    │
// │                                                      │
// ├──────────────────────────────────────────────────────┤
// │                                                      │
// │             <ActionFeed>                              │
// │   (Scrolling action log — full width)                │
// │                                                      │
// └──────────────────────────────────────────────────────┘
```

**Initialization flow in `page.tsx`:**

```
1. useEffect → fetch GET /api/pipelines
   → store.setPipelines(response.pipelines)

2. useWebSocket({
     onMetric:     store.handleMetric,
     onPrediction: store.handlePrediction,
     onAction:     store.handleAction,
   })

3. Render layout with all 4 sections
```

---

#### [NEW] [Dockerfile](file:///c:/Github/Pulse/Pulse/frontend/Dockerfile)

Production Docker image:

```dockerfile
# ── Stage 1: Build ──
FROM node:20-alpine AS builder

WORKDIR /app
COPY package*.json ./
RUN npm ci

COPY . .
RUN npm run build

# ── Stage 2: Runtime ──
FROM node:20-alpine AS runner

WORKDIR /app
ENV NODE_ENV=production

# Copy standalone build output
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static
COPY --from=builder /app/public ./public

EXPOSE 3000
CMD ["node", "server.js"]
```

**Image size target:** ~120 MB (standalone mode)

---

#### [MODIFY] [docker-compose.yml](file:///c:/Github/Pulse/Pulse/infrastructure/docker-compose.yml)

Add the frontend service:

```yaml
  # ── Pulse Dashboard (Next.js) ──
  pulse-dashboard:
    build: ../frontend
    environment:
      - NEXT_PUBLIC_WS_URL=ws://pulse-backend:8000/ws
      - NEXT_PUBLIC_API_URL=http://pulse-backend:8000/api
    ports:
      - "3000:3000"
    depends_on:
      - pulse-backend
    networks: [pulse-net]
```

---

## Complete File Summary

| # | File | Type | Component |
|---|---|---|---|
| 1 | `frontend/.env.local` | [NEW] | Configuration |
| 2 | `frontend/next.config.js` | [MODIFY] | Next.js config |
| 3 | `frontend/tailwind.config.ts` | [NEW] | Design system |
| 4 | `frontend/Dockerfile` | [NEW] | Container build |
| 5 | `frontend/src/app/globals.css` | [NEW] | Global styles |
| 6 | `frontend/src/app/layout.tsx` | [NEW] | Root layout shell |
| 7 | `frontend/src/app/page.tsx` | [NEW] | Main dashboard page |
| 8 | `frontend/src/app/pipeline/[id]/page.tsx` | [NEW] | Pipeline detail page |
| 9 | `frontend/src/lib/types.ts` | [NEW] | TypeScript interfaces |
| 10 | `frontend/src/lib/constants.ts` | [NEW] | Colors, config values |
| 11 | `frontend/src/lib/utils.ts` | [NEW] | Helper functions |
| 12 | `frontend/src/hooks/useWebSocket.ts` | [NEW] | WebSocket hook |
| 13 | `frontend/src/stores/fleetStore.ts` | [NEW] | Zustand state store |
| 14 | `frontend/src/components/Sidebar.tsx` | [NEW] | Navigation sidebar |
| 15 | `frontend/src/components/Header.tsx` | [NEW] | Top header bar |
| 16 | `frontend/src/components/ConnectionIndicator.tsx` | [NEW] | WS status widget |
| 17 | `frontend/src/components/StatusBadge.tsx` | [NEW] | Health badge |
| 18 | `frontend/src/components/FleetOverview.tsx` | [NEW] | Pipeline cards grid |
| 19 | `frontend/src/components/TopologyGraph.tsx` | [NEW] | React Flow graph |
| 20 | `frontend/src/components/MetricCharts.tsx` | [NEW] | Recharts live plots |
| 21 | `frontend/src/components/ActionFeed.tsx` | [NEW] | Scrolling audit log |
| 22 | `frontend/src/components/PipelineDetail.tsx` | [NEW] | Drill-down view |
| 23 | `frontend/src/styles/topology.css` | [NEW] | React Flow styles |
| 24 | `infrastructure/docker-compose.yml` | [MODIFY] | Add dashboard service |

**Total: 23 new files + 1 modified file (next.config.js already exists from scaffolding, overwritten)**

---

## Verification Plan

### Phase-by-Phase Testing

#### Phase 1: Project Scaffolding

```bash
cd frontend
npm run dev
# Open http://localhost:3000
# Verify: Next.js welcome page renders
# Verify: Tailwind CSS is working (test with a utility class)
```

#### Phase 2: Design System

```bash
# Create a test page with:
# - .glass-card div
# - .status-dot-healthy / .status-dot-transient / .status-dot-danger dots
# - .pipeline-card with hover effect
# Verify: dark theme, glassmorphism, glow animations all render correctly
```

#### Phase 4: WebSocket Hook

```bash
# 1. Start backend: cd backend && uvicorn app.main:app --reload
# 2. Start frontend: cd frontend && npm run dev
# 3. Open browser console
# Verify: "[WebSocket] Connected ✅" appears
# Verify: Messages logged as metrics stream in from agents
# 4. Stop backend → Verify: auto-reconnect messages appear with backoff
# 5. Restart backend → Verify: reconnection succeeds
```

#### Phase 5: Zustand Store

```bash
# Open React DevTools → Components tab
# Verify: fleetStore state shows:
#   - pipelines map populates as metrics arrive
#   - containers within each pipeline update every 3 seconds
#   - metrics_history arrays grow (capped at 200)
#   - actions array updates on remediation events
#   - health aggregation is correct (worst-state-wins)
```

#### Phase 6: Fleet Overview

```bash
# Verify:
# - Pipeline cards appear in a responsive grid
# - Cards show: name, environment tag, container count, health dots
# - Hover: card lifts with shadow
# - Click: navigates to /pipeline/[id]
# - Danger state: red glow animation on card
# - Empty state: "No pipelines registered" message
```

#### Phase 7: Topology Graph

```bash
# Verify:
# - Pipeline nodes appear on left, container nodes on right
# - Edges connect pipelines to their containers
# - Node colors update live as predictions change
# - Minimap in bottom-right corner
# - Zoom/fit controls work
# - Click on container highlights it
# - Animated dashed edges show "data flowing" effect
```

#### Phase 8: Live Charts

```bash
# Verify:
# - 3 charts render (CPU, Memory, Network)
# - Charts auto-update as new metrics arrive (every 3 seconds)
# - X-axis shows timestamps, Y-axis shows correct units
# - Gradient fills render correctly
# - Tooltip shows exact values on hover
# - Chart smoothly scrolls as new data pushes old data out
```

#### Phase 9: Action Feed + Full Dashboard

```bash
# Verify:
# - Action cards appear when remediation occurs
# - Cards are color-coded by result (green/red/amber)
# - Confidence bar renders correctly
# - Newest actions appear at top with slide-in animation
# - Pipeline detail page loads via /pipeline/[id]
# - All 4 sections render together in the main page layout
```

### End-to-End Integration Test

```bash
# 1. Start full stack
cd infrastructure
docker compose up -d

# 2. Open dashboard
open http://localhost:3000

# 3. Verify live data flow:
#    - Fleet Overview shows registered pipelines
#    - Topology graph renders with correct colors
#    - Charts update every 3 seconds
#    - Connection indicator shows "Live" with message count

# 4. Trigger a crash scenario:
cd infrastructure
./scripts/stress_test.sh crash 5

# 5. Watch the dashboard:
#    - Affected container turns red in topology
#    - CPU/memory charts spike
#    - Action feed shows the remediation event
#    - After cooldown, container recovers to green

# 6. Test responsiveness:
#    - Resize browser to tablet/mobile widths
#    - Verify grid reflows, charts resize, sidebar collapses
```

### Manual Verification Checklist

- [ ] Next.js dev server starts without errors
- [ ] Tailwind CSS dark theme renders correctly
- [ ] Google Font (Inter) loads from CDN
- [ ] WebSocket connects to backend and stays alive
- [ ] Auto-reconnect works after backend restart
- [ ] Connection indicator accurately reflects WS state
- [ ] Pipeline cards populate from REST API + live metrics
- [ ] Environment tags show correct colors (prod=red, staging=amber, dev=blue)
- [ ] Topology graph renders all pipelines and containers
- [ ] Node colors update live based on ML predictions
- [ ] React Flow minimap and controls work
- [ ] Charts render with gradient fills and dark theme
- [ ] Charts auto-scroll as new data arrives every 3 seconds
- [ ] Action Feed shows remediation events with correct styling
- [ ] Suppressed actions show amber styling with cooldown info
- [ ] Pipeline detail page loads via `/pipeline/[id]` route
- [ ] Back navigation returns to main dashboard
- [ ] Dashboard performs smoothly with 3+ pipelines and 10+ containers
- [ ] Docker production build works (`npm run build` + `Dockerfile`)
- [ ] No console errors in browser developer tools

