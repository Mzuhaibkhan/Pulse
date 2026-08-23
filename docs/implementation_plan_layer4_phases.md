# Layer 4 — Management Console (The Face): 5-Phase Implementation Blueprint

> **Scope:** Complete step-by-step implementation guide for the Next.js real-time dashboard — project scaffolding, design system, data layer (WebSocket + Zustand), UI components (Fleet Overview, Topology, Charts, Action Feed), pipeline drill-down, loading/error states, and Docker production build
> **Target Directory:** `c:\Github\Pulse\Pulse\frontend\`
> **Architecture Reference:** [ARCHITECTURE.md](file:///c:/Github/Pulse/Pulse/docs/ARCHITECTURE.md)
> **Improved Plan Reference:** [implementation_plan_layer4.md](file:///c:/Github/Pulse/Pulse/docs/implementation_plan_layer4.md)
> **Total Estimated Files:** 29
> **Total Estimated Lines of Code:** ~4,500

---

## How to Read This Document

This document breaks the entire Layer 4 dashboard into **5 sequential phases**. Each phase is self-contained, produces a **testable deliverable**, and must be verified before proceeding to the next. Within each phase, every file is specified with:

- **Complete TypeScript interfaces** with every property, type, and JSDoc comment
- **React component props** — exact prop signatures and default values
- **CSS class specifications** — Tailwind utilities, custom classes, animation keyframes
- **State management logic** — Zustand store shape, actions, selectors
- **WebSocket protocol** — message schemas, routing, reconnection strategy
- **Layout specifications** — exact grid/flex configurations, responsive breakpoints
- **Verification commands** — exact steps to test each phase visually

```mermaid
graph LR
    P1["Phase 1\nProject Setup\n& Design System"]
    P2["Phase 2\nTypes, Config\n& Data Layer"]
    P3["Phase 3\nLayout Shell\n& Navigation"]
    P4["Phase 4\nCore Views\n& Components"]
    P5["Phase 5\nDrill-Down,\nDocker & Polish"]

    P1 --> P2 --> P3 --> P4 --> P5

    style P1 fill:#16213e,stroke:#a6e3a1,color:#cdd6f4
    style P2 fill:#16213e,stroke:#89b4fa,color:#cdd6f4
    style P3 fill:#16213e,stroke:#f9e2af,color:#cdd6f4
    style P4 fill:#16213e,stroke:#cba6f7,color:#cdd6f4
    style P5 fill:#16213e,stroke:#e94560,color:#cdd6f4
```

---

# Phase 1: Project Setup & Design System

**Objective:** Initialize the Next.js project with all dependencies, configure Tailwind CSS with the Pulse design system (colors, fonts, animations, shadows), and establish the global CSS foundation. After this phase, `npm run dev` will start a working Next.js app with the dark theme, glassmorphism styles, and all animation keyframes ready.

**Deliverables:**
- Initialized Next.js 14 project with TypeScript + Tailwind + ESLint
- All npm dependencies installed (`reactflow`, `recharts`, `zustand`, `lucide-react`, `clsx`, `date-fns`)
- `tailwind.config.ts` with full Pulse design system
- `globals.css` with base styles, component utilities, React Flow overrides
- `.env.local` with development WebSocket/API URLs
- `next.config.js` with standalone output + API proxy rewrites

**Estimated time:** 2-3 hours

---

## 1.1 — Project Initialization

### Step 1: Create Next.js Project

```bash
cd c:\Github\Pulse\Pulse
mkdir frontend
cd frontend
npx -y create-next-app@latest ./ --typescript --tailwind --eslint --app --src-dir --import-alias "@/*" --no-turbopack
```

**What this creates:**
- `src/app/` directory (App Router)
- `tailwind.config.ts` (we will overwrite)
- `tsconfig.json` with path aliases (`@/*` → `src/*`)
- `package.json` with Next.js + React + TypeScript + Tailwind

### Step 2: Install Additional Dependencies

```bash
npm install reactflow recharts zustand lucide-react clsx date-fns
npm install -D @types/node
```

**Dependency matrix:**

| Package | Version | Purpose | Used In |
|---|---|---|---|
| `reactflow` | `^11.11` | Interactive topology graph — nodes, edges, minimap, zoom controls | `TopologyGraph.tsx` |
| `recharts` | `^2.12` | Time-series charts — `AreaChart`, `LineChart`, `ResponsiveContainer` | `MetricCharts.tsx` |
| `zustand` | `^4.5` | Lightweight state management — handles 100+ metric updates/sec | `fleetStore.ts` |
| `lucide-react` | `^0.441` | Modern icon library — 1000+ icons, tree-shakeable | `Sidebar.tsx`, `Header.tsx`, `ActionFeed.tsx` |
| `clsx` | `^2.1` | Conditional CSS class utility — replaces ternary className chains | All components |
| `date-fns` | `^3.6` | Date formatting — `formatDistanceToNow`, `format` for timestamps | `utils.ts`, `ActionFeed.tsx` |

### Step 3: Verify Installation

```bash
npm run dev
# Open http://localhost:3000
# Expected: Next.js default page renders with Tailwind working
```

---

## 1.2 — Environment Configuration

**File:** [.env.local](file:///c:/Github/Pulse/Pulse/frontend/.env.local)

```env
# ══════════════════════════════════════════════════════════════
# Pulse Dashboard — Environment Variables
# These are embedded at BUILD TIME via next.config.js
# ══════════════════════════════════════════════════════════════

# WebSocket URL for real-time metric streaming
# Development: ws://localhost:8000/ws
# Production (Docker): ws://pulse-backend:8000/ws
NEXT_PUBLIC_WS_URL=ws://localhost:8000/ws

# REST API URL for pipeline registration + initial state
# Development: http://localhost:8000/api
# Production (Docker): http://pulse-backend:8000/api
NEXT_PUBLIC_API_URL=http://localhost:8000/api
```

---

## 1.3 — Next.js Configuration

**File:** [next.config.js](file:///c:/Github/Pulse/Pulse/frontend/next.config.js)

```js
/** @type {import('next').NextConfig} */
const nextConfig = {
  // Output as standalone for Docker deployment
  // This bundles the server + node_modules into a self-contained directory
  output: 'standalone',

  // Environment variables exposed to the client (NEXT_PUBLIC_ prefix)
  env: {
    NEXT_PUBLIC_WS_URL: process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000/ws',
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api',
  },

  // Proxy API requests to backend in development
  // This avoids CORS issues when frontend (port 3000) calls backend (port 8000)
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

**Key configuration decisions:**
- **`output: 'standalone'`**: Produces a self-contained build that doesn't need `node_modules` at runtime — critical for the Docker multi-stage build (~120 MB image instead of ~600 MB).
- **API rewrites**: During development, `/api/pipelines` on port 3000 proxies to `http://localhost:8000/api/pipelines` — no CORS configuration needed.
- **`NEXT_PUBLIC_` prefix**: These variables are embedded into the client-side JavaScript at build time. They're NOT secret.

---

## 1.4 — Tailwind Design System

**File:** [tailwind.config.ts](file:///c:/Github/Pulse/Pulse/frontend/tailwind.config.ts)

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
          // Base backgrounds (darkest to lightest)
          base:     '#1a1a2e',     // deepest background — body, page
          surface:  '#16213e',     // card backgrounds — panels, containers
          overlay:  '#0f3460',     // elevated surfaces — dropdowns, modals
          // Brand accent
          primary:  '#e94560',     // Pulse brand red — CTA, highlights
          accent:   '#533483',     // purple accent — secondary highlights
          // ML State colors (matching architecture diagram)
          healthy:  '#a6e3a1',     // 🟢 green — state 0 (HEALTHY)
          transient:'#f9e2af',     // 🟡 amber — state 1 (TRANSIENT_SPIKE)
          danger:   '#e94560',     // 🔴 red   — state 2 (IMPENDING_CRASH)
          // Text hierarchy
          text:     '#cdd6f4',     // primary text — headings, values
          subtext:  '#a6adc8',     // secondary text — labels, descriptions
          muted:    '#585b70',     // muted/disabled — inactive elements
          // Functional colors
          blue:     '#89b4fa',     // info, links, memory charts
          lavender: '#cba6f7',     // topology nodes, network charts
          teal:     '#94e2d5',     // success actions, positive trends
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
        'shimmer':       'shimmer 2s ease-in-out infinite',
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
        shimmer: {
          '0%':   { backgroundPosition: '-200% 0' },
          '100%': { backgroundPosition: '200% 0' },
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

**Color system rationale:**
- **3-level background hierarchy** (`base` → `surface` → `overlay`) creates visual depth without pure black
- **ML state colors** are instantly recognizable: green=good, amber=warning, red=critical
- **Text hierarchy** (`text` → `subtext` → `muted`) provides information priority at a glance
- All colors are derived from the Catppuccin Mocha palette for proven readability on dark backgrounds

---

## 1.5 — Global Styles

**File:** [globals.css](file:///c:/Github/Pulse/Pulse/frontend/src/app/globals.css)

```css
@tailwind base;
@tailwind components;
@tailwind utilities;

/* ── Google Font: Inter + JetBrains Mono ── */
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

  /* Custom scrollbar (WebKit) */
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

  /* Loading skeleton shimmer */
  .skeleton {
    @apply bg-gradient-to-r from-pulse-surface via-pulse-overlay/30 to-pulse-surface
           bg-[length:200%_100%] animate-shimmer rounded-lg;
  }
}

/* ── React Flow Custom Styles ── */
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

## Phase 1 — Verification Checklist

```bash
cd c:\Github\Pulse\Pulse\frontend

# Step 1: Start dev server
npm run dev
# Open http://localhost:3000
# Expected: Page renders with dark background (#1a1a2e)

# Step 2: Test Tailwind classes in browser DevTools
# Add to any element: class="glass-card p-8 text-pulse-text"
# Expected: Semi-transparent card with blur and rounded corners

# Step 3: Test status dots
# Add: class="status-dot status-dot-healthy"
# Expected: Green dot with subtle green glow
# Add: class="status-dot status-dot-danger"
# Expected: Red dot with pulsing red glow animation

# Step 4: Test fonts
# Expected: Body text renders in Inter font
# Add: class="font-mono"
# Expected: Text renders in JetBrains Mono

# Step 5: Verify no console errors
# Open browser DevTools → Console tab
# Expected: Zero errors, zero warnings
```

---

# Phase 2: Types, Config & Data Layer

**Objective:** Define all TypeScript interfaces matching the Layer 2 WebSocket/REST schemas, create the constants/utilities module, build the WebSocket connection hook with auto-reconnect, and implement the Zustand state store for fleet data management. After this phase, the dashboard can connect to the backend, receive live data, and store it in reactive state — but has no UI yet.

**Deliverables:**
- `src/lib/types.ts` — Complete TypeScript interfaces for all data shapes
- `src/lib/constants.ts` — Color maps, config values, buffer sizes
- `src/lib/utils.ts` — Helper functions for formatting and aggregation
- `src/hooks/useWebSocket.ts` — WebSocket hook with exponential backoff reconnect
- `src/stores/fleetStore.ts` — Zustand store with rolling buffers and fleet aggregation

**Dependencies:** Phase 1 (project setup)

**Estimated time:** 4-5 hours

---

## 2.1 — TypeScript Interfaces

**File:** [types.ts](file:///c:/Github/Pulse/Pulse/frontend/src/lib/types.ts)

**Purpose:** Single source of truth for ALL data shapes flowing through the dashboard. Every WebSocket message, REST API response, and client-side aggregation is typed here.

### Health State Enum

```ts
export enum HealthState {
  HEALTHY = 0,            // Normal operating range — green
  TRANSIENT_SPIKE = 1,    // High CPU, recovers naturally — amber
  IMPENDING_CRASH = 2,    // Sustained exhaustion, failure within 3 min — red
}
```

**CRITICAL:** These numeric values MUST match the ML classifier output (`system_state` column). The backend sends the integer, the frontend maps it to colors/labels.

### WebSocket Message Types

| Message Type | Source | Frequency | Data Shape |
|---|---|---|---|
| `metric` | Backend broadcasts telemetry | Every 3 seconds per container | `MetricPayload` |
| `prediction` | Backend broadcasts ML result | Every 3 seconds per container | `PredictionResult` |
| `action` | Backend broadcasts remediation | On-demand (when action taken) | `ActionEvent` |

### Complete Interface List

| Interface | Purpose | Key Fields |
|---|---|---|
| `MetricData` | Raw metric values from C++ agent | `cpu_usage_pct`, `memory_usage_mb`, `memory_limit_mb`, 6 more |
| `MetricPayload` | WebSocket "metric" message | `pipeline_id`, `container_id`, `timestamp`, `metrics: MetricData` |
| `PredictionResult` | WebSocket "prediction" message | `state: HealthState`, `confidence: number`, `features: {...}` |
| `ActionEvent` | WebSocket "action" message | `action_type`, `result`, `confidence`, `cooldown_ttl_sec` |
| `WSMessage` | Envelope wrapping all WS messages | `type: 'metric' \| 'prediction' \| 'action'`, `data`, `timestamp` |
| `PipelineConfig` | REST API pipeline registration | `pipeline_id`, `display_name`, `environment`, `host`, `port` |
| `ContainerState` | Client-side container aggregation | `health`, `confidence`, `last_metric`, `metrics_history: MetricPoint[]` |
| `PipelineState` | Client-side pipeline aggregation | `config`, `containers: Map`, `aggregate_health`, health counts |
| `MetricPoint` | Single point in time-series chart | `timestamp`, `cpu`, `memory`, `network_rx`, `network_tx` |
| `TopologyNodeData` | React Flow node payload | `label`, `type: 'pipeline' \| 'container'`, `health`, `cpu`, `memory` |

---

## 2.2 — Constants & Configuration

**File:** [constants.ts](file:///c:/Github/Pulse/Pulse/frontend/src/lib/constants.ts)

### Color Mappings

| Map | Key | Purpose |
|---|---|---|
| `STATE_COLORS` | `HealthState → hex string` | Recharts line/fill colors |
| `STATE_BG_CLASSES` | `HealthState → Tailwind class` | Background color classes |
| `STATE_DOT_CLASSES` | `HealthState → custom CSS class` | Status dot with glow |
| `STATE_LABELS` | `HealthState → human string` | "Healthy", "Transient Spike", "Impending Crash" |
| `STATE_ICONS` | `HealthState → emoji` | 🟢, 🟡, 🔴 |
| `ENV_COLORS` | `string → Tailwind classes` | Environment tag colors (prod=red, staging=amber, dev=blue) |
| `ACTION_RESULT_COLORS` | `string → Tailwind classes` | Action result borders (success=green, failed=red, suppressed=amber) |

### Buffer Configuration

```ts
export const MAX_METRIC_BUFFER_SIZE = 200;  // 200 × 3s = 10 minutes of history
export const CHART_VISIBLE_POINTS = 100;    // ~5 minutes visible window in charts
export const MAX_ACTIONS = 500;             // Cap action feed entries in memory
```

### Chart Colors

```ts
export const CHART_COLORS = {
  cpu:        '#e94560',    // Pulse brand red
  memory:     '#89b4fa',    // Blue
  network_rx: '#a6e3a1',    // Green
  network_tx: '#cba6f7',    // Purple/lavender
};
```

---

## 2.3 — Utility Functions

**File:** [utils.ts](file:///c:/Github/Pulse/Pulse/frontend/src/lib/utils.ts)

| Function | Parameters | Returns | Description |
|---|---|---|---|
| `aggregateHealth(containers)` | `Map<string, ContainerState>` | `HealthState` | Worst-state-wins: if ANY container is IMPENDING_CRASH, pipeline is red |
| `formatPercent(value)` | `number` | `string` | `72.4` → `"72.4%"` |
| `formatMB(value)` | `number` | `string` | `1536` → `"1.5 GB"`, `256` → `"256 MB"` |
| `formatBytes(bytes)` | `number` | `string` | Adaptive: B → KB → MB → GB |
| `formatTimestamp(iso)` | `string` | `string` | ISO → `"14:30:05"` (using `date-fns/format`) |
| `formatTimeAgo(iso)` | `string` | `string` | ISO → `"3 seconds ago"` (using `date-fns/formatDistanceToNow`) |
| `shortId(id)` | `string` | `string` | First 12 chars of container ID |

---

## 2.4 — WebSocket Connection Hook

**File:** [useWebSocket.ts](file:///c:/Github/Pulse/Pulse/frontend/src/hooks/useWebSocket.ts)

**Purpose:** Manages the persistent WebSocket connection to the Pulse backend. This is the ONLY data ingestion point — all telemetry, predictions, and action events arrive through this single channel.

### Hook Interface

```ts
interface UseWebSocketOptions {
  onMetric?: (data: MetricPayload) => void;
  onPrediction?: (data: PredictionResult) => void;
  onAction?: (data: ActionEvent) => void;
  autoReconnect?: boolean;     // default: true
  maxRetries?: number;         // default: Infinity
}

// Returns:
interface UseWebSocketReturn {
  status: ConnectionStatus;     // 'connecting' | 'connected' | 'disconnected' | 'error'
  messageCount: number;        // total messages received since connection
  connect: () => void;         // manual connect trigger
  disconnect: () => void;      // manual disconnect
  isConnected: boolean;        // convenience: status === 'connected'
}
```

### Reconnection Strategy

```
Attempt 1: wait 1 second
Attempt 2: wait 2 seconds
Attempt 3: wait 4 seconds
Attempt 4: wait 8 seconds
Attempt 5: wait 16 seconds
Attempt 6+: wait 30 seconds (max cap)

Formula: delay = min(1000 * 2^attempt, 30000)
```

### Message Routing Logic

```
WebSocket.onmessage(event):
  1. Parse JSON: message = JSON.parse(event.data)
  2. Increment messageCount
  3. Route by message.type:
     - "metric"     → callbacksRef.current.onMetric(message.data)
     - "prediction"  → callbacksRef.current.onPrediction(message.data)
     - "action"      → callbacksRef.current.onAction(message.data)
     - default       → console.warn("Unknown type")
  4. Catch parse errors → console.error, don't crash
```

**Key design decisions:**
- **Callback refs**: `onMetric`/`onPrediction`/`onAction` are stored in `useRef` to prevent the WebSocket from disconnecting/reconnecting when parent component re-renders with new callback references.
- **Single connection**: Guard against duplicate connections — check `readyState` before creating new `WebSocket()`.
- **Retry reset**: `retriesRef.current = 0` on successful `onopen` — each disconnect starts fresh backoff.

---

## 2.5 — Zustand State Store

**File:** [fleetStore.ts](file:///c:/Github/Pulse/Pulse/frontend/src/stores/fleetStore.ts)

**Purpose:** Central state management for all fleet data. Handles high-velocity WebSocket updates (~33 messages/sec for 10 containers) with immutable state updates and rolling buffers.

### Store Shape

```ts
interface FleetStore {
  // ── State ──
  pipelines: Map<string, PipelineState>;    // pipeline_id → full state
  actions: ActionEvent[];                    // newest-first, capped at 500
  lastUpdated: string | null;               // ISO timestamp of last metric

  // ── Actions (called by WebSocket handlers) ──
  handleMetric: (payload: MetricPayload) => void;
  handlePrediction: (prediction: PredictionResult) => void;
  handleAction: (action: ActionEvent) => void;
  setPipelines: (configs: PipelineConfig[]) => void;

  // ── Selectors ──
  getPipeline: (id: string) => PipelineState | undefined;
  getContainer: (pid: string, cid: string) => ContainerState | undefined;
  getAllContainers: () => ContainerState[];
  getRecentActions: (limit?: number) => ActionEvent[];
  getFleetHealth: () => { total, healthy, transient, danger };
}
```

### `handleMetric()` — Core Data Ingestion

This is the most frequently called function (~33 times/sec for 10 containers). It must be fast.

**Algorithm:**
```
1. Clone pipelines Map (immutable update)
2. Get or create pipeline for payload.pipeline_id
   - Auto-create with defaults if not registered via REST
3. Clone containers Map
4. Get or create container for payload.container_id
   - Initialize with HEALTHY state if new
5. Update container.last_metric = payload.metrics
6. Update container.last_updated = payload.timestamp
7. Create MetricPoint from payload (cpu, memory, network_rx, network_tx)
8. Append to container.metrics_history
9. If history.length > MAX_METRIC_BUFFER_SIZE (200):
   - splice(0, history.length - 200) — discard oldest points
10. Recount health states across all containers in pipeline
11. Recompute pipeline.aggregate_health = aggregateHealth(containers)
12. Return new state
```

### `handlePrediction()` — Health State Update

```
1. Find pipeline and container from prediction.pipeline_id + container_id
2. Update container.health = prediction.state
3. Update container.confidence = prediction.confidence
4. Recount health states across all containers in pipeline
5. Recompute pipeline.aggregate_health
```

### `handleAction()` — Action Feed Update

```
1. Prepend action to actions array (newest first)
2. Slice to MAX_ACTIONS (500) to prevent memory growth
```

### `setPipelines()` — REST API Initialization

Called once on page load after `GET /api/pipelines`:
```
1. For each PipelineConfig:
   a. If pipeline already exists → update config, keep containers
   b. If new → create with empty containers Map
```

---

## Phase 2 — Verification Checklist

```bash
cd c:\Github\Pulse\Pulse\frontend

# Step 1: TypeScript compilation
npx tsc --noEmit
# Expected: Zero type errors

# Step 2: Test WebSocket hook (requires backend running)
# Start backend: cd ../backend && uvicorn app.main:app --reload
npm run dev
# Open browser console
# Expected: "[WebSocket] Connecting to ws://localhost:8000/ws..."
# If backend is running: "[WebSocket] Connected ✅"
# If backend is NOT running: reconnect messages with increasing delays

# Step 3: Test Zustand store
# In browser console:
#   const store = window.__ZUSTAND_STORE__;
#   (accessible via React DevTools)
# Expected: store.pipelines is a Map, store.actions is []
```

---

# Phase 3: Layout Shell & Navigation

**Objective:** Build the application shell — root layout with dark theme, fixed sidebar navigation, top header with fleet health summary and connection indicator, and reusable StatusBadge component. After this phase, the dashboard has a professional-looking dark navigation frame with live connection status.

**Deliverables:**
- `src/app/layout.tsx` — Root layout with dark theme + fonts
- `src/components/Sidebar.tsx` — Fixed icon sidebar with 4 navigation items
- `src/components/Header.tsx` — Top bar with logo, fleet health pills, connection status
- `src/components/ConnectionIndicator.tsx` — WebSocket status widget
- `src/components/StatusBadge.tsx` — Reusable health state badge
- `src/components/LoadingSkeleton.tsx` — Shimmer loading cards
- `src/components/EmptyState.tsx` — Empty state illustration

**Dependencies:** Phase 2 (types, constants, hooks, store)

**Estimated time:** 4-5 hours

---

## 3.1 — Root Layout

**File:** [layout.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/app/layout.tsx)

```tsx
import type { Metadata } from 'next';
import { Inter } from 'next/font/google';
import './globals.css';
import Sidebar from '@/components/Sidebar';
import Header from '@/components/Header';

const inter = Inter({ subsets: ['latin'] });

export const metadata: Metadata = {
  title: 'Pulse — Self-Healing DevOps Engine',
  description: 'Real-time container health monitoring and autonomous remediation dashboard',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <body className={`${inter.className} flex min-h-screen`}>
        {/* Fixed sidebar — 64px wide, icon-only */}
        <Sidebar />

        {/* Main content area */}
        <div className="flex-1 ml-16 flex flex-col">
          <Header />
          <main className="flex-1 p-6 overflow-y-auto">
            {children}
          </main>
        </div>
      </body>
    </html>
  );
}
```

**Layout structure:**
```
┌────┬──────────────────────────────────────────┐
│    │              <Header>                     │
│ S  ├──────────────────────────────────────────┤
│ i  │                                          │
│ d  │              <main>                      │
│ e  │              {children}                  │
│ b  │                                          │
│ a  │                                          │
│ r  │                                          │
│    │                                          │
└────┴──────────────────────────────────────────┘
```

---

## 3.2 — Sidebar Navigation

**File:** [Sidebar.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/Sidebar.tsx)

**Props:** None (reads route from `usePathname()`)

**Navigation items:**

| Icon | Label | Route/Anchor | Lucide Icon Name |
|---|---|---|---|
| Fleet | Fleet Overview | `/` (scroll to #fleet) | `LayoutGrid` |
| Topology | Topology Graph | `#topology` | `Network` |
| Charts | Live Charts | `#charts` | `BarChart3` |
| Actions | Action Feed | `#actions` | `ScrollText` |

**Visual specification:**
- Width: `w-16` (64px)
- Position: `fixed left-0 top-0 h-screen`
- Background: `glass-card` (semi-transparent with backdrop blur)
- Border: `border-r border-white/5`
- Logo: Pulse icon at top with `animate-pulse-glow` on red dot
- Icons: `24px`, centered, `text-pulse-muted` default, `text-pulse-primary` when active
- Tooltip: Show label on hover with `group` + hidden tooltip div
- Z-index: `z-50` (above all content)

---

## 3.3 — Header Bar

**File:** [Header.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/Header.tsx)

**Purpose:** Top bar showing system overview at a glance.

**3-section layout:**

| Section | Position | Content |
|---|---|---|
| Left | `flex items-center gap-3` | "Pulse" text in bold + small version badge |
| Center | `flex items-center gap-4` | 3 fleet health summary pills: `🟢 N Healthy`, `🟡 N Transient`, `🔴 N At-Risk` |
| Right | `flex items-center gap-3` | `<ConnectionIndicator>` + timestamp of last update |

**Data source:** `useFleetStore().getFleetHealth()` for health counts, `useFleetStore().lastUpdated` for timestamp.

**Height:** `h-14` (56px)
**Background:** `bg-pulse-base/80 backdrop-blur-lg border-b border-white/5`

---

## 3.4 — Connection Indicator

**File:** [ConnectionIndicator.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/ConnectionIndicator.tsx)

**Props:**
```ts
interface ConnectionIndicatorProps {
  status: ConnectionStatus;    // from useWebSocket
  messageCount: number;        // total messages received
}
```

**4 states:**

| Status | Dot | Text | Animation |
|---|---|---|---|
| `connected` | `bg-pulse-healthy` | "Live" + `{messageCount} msgs` | Static green glow |
| `connecting` | `bg-pulse-transient` | "Connecting..." | `animate-status-blink` |
| `disconnected` | `bg-pulse-danger` | "Offline" | Static |
| `error` | `bg-pulse-danger` | "Error" + retry button | `animate-pulse-glow` |

---

## 3.5 — StatusBadge (Reusable)

**File:** [StatusBadge.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/StatusBadge.tsx)

**Props:**
```ts
interface StatusBadgeProps {
  health: HealthState;
  confidence?: number;         // 0-1 float, shown as percentage
  size?: 'sm' | 'md' | 'lg';  // default: 'md'
  showLabel?: boolean;         // default: true
}
```

**Rendering:**
- Colored dot (using `STATE_DOT_CLASSES`)
- State label (using `STATE_LABELS`) — "Healthy", "Transient Spike", "Impending Crash"
- Optional confidence: `"(94%)"` in `text-pulse-subtext`

**Used in:** `FleetOverview.tsx`, `TopologyGraph.tsx`, `PipelineDetail.tsx`

---

## 3.6 — Loading Skeleton

**File:** [LoadingSkeleton.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/LoadingSkeleton.tsx)

**Purpose:** Shimmer placeholder cards shown while initial data is loading from REST API.

**Variants:**
- `CardSkeleton`: 4-column grid of shimmer rectangles matching pipeline card shape
- `ChartSkeleton`: Full-width shimmer rectangle matching chart area
- `FeedSkeleton`: Stacked thin shimmer bars matching action feed items

---

## 3.7 — Empty State

**File:** [EmptyState.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/EmptyState.tsx)

**Props:**
```ts
interface EmptyStateProps {
  icon: React.ReactNode;       // Lucide icon
  title: string;               // "No pipelines registered"
  description: string;         // "Connect a pipeline to see data here"
}
```

**Used when:** No pipelines registered, no actions in feed, no containers in pipeline.

---

## Phase 3 — Verification Checklist

```bash
cd c:\Github\Pulse\Pulse\frontend
npm run dev

# Open http://localhost:3000
# Expected:
# - Dark background (#1a1a2e)
# - Fixed sidebar on left with 4 icon buttons
# - Header at top with "Pulse" title
# - Connection indicator showing "Connecting..." or "Offline" (if no backend)
# - Hover over sidebar icons → tooltip appears
# - No content in main area yet (empty state or loading skeleton)
# - Inter font renders for all text
# - No console errors
```

---

# Phase 4: Core Views & Components

**Objective:** Build the 4 primary dashboard views — Fleet Overview grid of pipeline cards, Interactive Topology graph with React Flow, Live Metric Charts with Recharts, and Action Feed with scrolling audit log. After this phase, the main dashboard page is fully functional with live data visualization.

**Deliverables:**
- `src/components/FleetOverview.tsx` — Pipeline cards grid
- `src/components/TopologyGraph.tsx` — React Flow directed graph
- `src/styles/topology.css` — Custom React Flow node styles
- `src/components/MetricCharts.tsx` — Recharts live time-series
- `src/components/ActionFeed.tsx` — Scrolling action audit log
- `src/app/page.tsx` — Main dashboard page wiring everything together

**Dependencies:** Phase 3 (layout, navigation, hooks, store)

**Estimated time:** 8-10 hours

---

## 4.1 — Fleet Overview Grid

**File:** [FleetOverview.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/FleetOverview.tsx)

**Purpose:** At-a-glance view of all pipelines as a responsive card grid.

**Props:**
```ts
interface FleetOverviewProps {
  onPipelineClick?: (pipelineId: string) => void;  // Navigate to drill-down
}
```

**Data source:** `useFleetStore()` — iterates `pipelines` Map

**Each pipeline card renders:**

| Element | Data Source | CSS Class | Visual |
|---|---|---|---|
| Pipeline name | `config.display_name` | `text-lg font-semibold text-pulse-text` | Bold heading |
| Environment tag | `config.environment` | `.env-tag` + `ENV_COLORS[env]` | Colored pill (prod=red, staging=amber, dev=blue) |
| Container count | `container_count` | `text-sm text-pulse-subtext` | "4 containers" with `Container` icon |
| Health bar | `healthy/transient/danger_count` | Custom flex bar | 3 colored segments proportional to counts |
| Aggregate health | `aggregate_health` | `STATE_DOT_CLASSES[health]` | Large dot with glow |
| Worst container | Max `health` value in containers | `text-sm` + status color | Container name + state |
| Last updated | `lastUpdated` via `formatTimeAgo()` | `text-xs text-pulse-muted` | "3 seconds ago" |

**Card container CSS:**
```
.pipeline-card (from globals.css)
  → glass-card + p-5 + cursor-pointer
  → hover:border-pulse-primary/30 + hover:translate-y-[-2px]
```

**Grid layout:**
```
grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4
```

**Empty state:** When `pipelines.size === 0`, render `<EmptyState icon={<Server />} title="No pipelines registered" />`

---

## 4.2 — Interactive Topology Graph

**File:** [TopologyGraph.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/TopologyGraph.tsx)

**Purpose:** Directed graph showing pipelines → containers with live health coloring.

**React Flow setup:**

```tsx
import ReactFlow, {
  MiniMap, Controls, Background,
  Node, Edge, NodeTypes,
} from 'reactflow';
import 'reactflow/dist/style.css';
```

**Node generation algorithm:**
```
For each pipeline in store.pipelines:
  1. Create pipeline node:
     - id: `pipeline-${pipeline_id}`
     - position: { x: 50, y: pipelineIndex * 200 }
     - type: 'pipelineNode'
     - data: { label, environment, container_count, health }

  2. For each container in pipeline.containers:
     Create container node:
     - id: `container-${container_id}`
     - position: { x: 400, y: pipelineIndex * 200 + containerIndex * 100 }
     - type: 'containerNode'
     - data: { label, health, cpu, memory, confidence }

  3. Create edge: pipeline → container
     - id: `edge-${pipeline_id}-${container_id}`
     - source: `pipeline-${pipeline_id}`
     - target: `container-${container_id}`
     - animated: true
     - style: { stroke: STATE_COLORS[container.health] }
```

**Custom node components:**

### PipelineNode

```tsx
function PipelineNode({ data }: { data: TopologyNodeData }) {
  // Renders:
  // - Pipeline name (bold)
  // - Environment tag (colored pill)
  // - Container count
  // - Gradient background: #16213e → #0f3460
  // - Border: white/10 default, green/amber/red based on aggregate health
}
```

### ContainerNode

```tsx
function ContainerNode({ data }: { data: TopologyNodeData }) {
  // Renders:
  // - Container name (mono font)
  // - CPU usage: "72.4%" in red
  // - Memory usage: "512 MB" in blue
  // - Health dot + confidence
  // - Border color matches health state
  // - IMPENDING_CRASH: pulseGlow animation on border
}
```

**React Flow features enabled:**
- `<MiniMap>` — Bottom-right corner, dark themed
- `<Controls>` — Zoom in/out, fit view buttons, dark themed
- `<Background>` — Subtle dot grid pattern
- `fitView` — Auto-zoom to show all nodes on mount
- `nodesDraggable` — Users can rearrange nodes

---

## 4.3 — Topology Styles

**File:** [topology.css](file:///c:/Github/Pulse/Pulse/frontend/src/styles/topology.css)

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
.pulse-container-node {
  background: #16213e;
  border: 2px solid rgba(255,255,255,0.1);
  border-radius: 10px;
  padding: 10px 14px;
  min-width: 180px;
  transition: all 0.3s ease;
}
.pulse-container-node[data-state="0"] { border-color: #a6e3a1; }
.pulse-container-node[data-state="1"] { border-color: #f9e2af; }
.pulse-container-node[data-state="2"] {
  border-color: #e94560;
  animation: pulseGlow 2s ease-in-out infinite;
}

/* Animated edges — "data flowing" effect */
.react-flow__edge-path {
  stroke-dasharray: 5;
  animation: flowDash 1s linear infinite;
}
@keyframes flowDash {
  to { stroke-dashoffset: -10; }
}
```

---

## 4.4 — Live Metric Charts

**File:** [MetricCharts.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/MetricCharts.tsx)

**Props:**
```ts
interface MetricChartsProps {
  containerId: string;
  pipelineId: string;
}
```

**Data source:** `useFleetStore().getContainer(pipelineId, containerId)?.metrics_history`

**3 stacked charts:**

| # | Chart | Data Key | Color | Gradient | Y-Axis |
|---|---|---|---|---|---|
| 1 | CPU Utilization | `cpu` | `#e94560` (red) | Red gradient fill | 0–100% |
| 2 | Memory Usage | `memory` | `#89b4fa` (blue) | Blue gradient fill | 0–`memory_limit_mb` |
| 3 | Network I/O | `network_rx`, `network_tx` | `#a6e3a1`, `#cba6f7` | Green + purple fills | Auto-scale |

**Recharts component structure per chart:**

```tsx
<ResponsiveContainer width="100%" height={200}>
  <AreaChart data={visibleData}>
    <defs>
      <linearGradient id="cpuGradient" x1="0" y1="0" x2="0" y2="1">
        <stop offset="5%" stopColor="#e94560" stopOpacity={0.3} />
        <stop offset="95%" stopColor="#e94560" stopOpacity={0} />
      </linearGradient>
    </defs>
    <XAxis
      dataKey="timestamp"
      tickFormatter={(ts) => format(new Date(ts), 'HH:mm:ss')}
      stroke="#585b70"
      fontSize={11}
    />
    <YAxis
      domain={[0, 100]}
      tickFormatter={(v) => `${v}%`}
      stroke="#585b70"
      fontSize={11}
      width={45}
    />
    <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
    <Tooltip
      contentStyle={{ background: '#16213e', border: '1px solid rgba(255,255,255,0.1)' }}
      labelFormatter={(ts) => format(new Date(ts), 'HH:mm:ss')}
    />
    <Area
      type="monotone"
      dataKey="cpu"
      stroke="#e94560"
      fill="url(#cpuGradient)"
      strokeWidth={2}
    />
  </AreaChart>
</ResponsiveContainer>
```

**Data windowing:** Only render last `CHART_VISIBLE_POINTS` (100) from `metrics_history`. This keeps the chart smooth even with 200 points in buffer.

---

## 4.5 — Action Feed

**File:** [ActionFeed.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/ActionFeed.tsx)

**Props:**
```ts
interface ActionFeedProps {
  pipelineFilter?: string;   // If set, only show actions for this pipeline
  maxItems?: number;          // Default: 50
}
```

**Data source:** `useFleetStore().getRecentActions(maxItems)`, optionally filtered by `pipelineFilter`

**Each action card layout:**

```
┌─────────────────────────────────────────────────────────┐
│ ◻ │ 14:30:05  │ ↻ Restart  │ dev-local / test-web │ ✅ │
│   │           │            │                      │ 94%│
│   │           │            │ [error message if any]     │
└─────────────────────────────────────────────────────────┘
  │                                                    │
  └── Left border color by result ─────────────────────┘
```

**Card styling by result:**

| Result | Left Border | Background Tint | Badge |
|---|---|---|---|
| `success` | `border-l-4 border-l-pulse-healthy` | `bg-pulse-healthy/5` | Green "Success" |
| `failed` | `border-l-4 border-l-pulse-danger` | `bg-pulse-danger/5` | Red "Failed" |
| `suppressed` | `border-l-4 border-l-pulse-transient` | `bg-pulse-transient/5` | Amber "Suppressed" |

**Action type icons (lucide-react):**

| Action Type | Icon | Label |
|---|---|---|
| `restart` | `RotateCcw` | "Restart Container" |
| `scale_up` | `ArrowUpCircle` | "Scale Up" |
| `scale_down` | `ArrowDownCircle` | "Scale Down" |

**Behavior:**
- New actions appear at top with `animate-slide-in`
- Auto-scroll to top when new action arrives (unless user is scrolled down)
- Confidence shown as small progress bar
- Empty state: `<EmptyState icon={<ScrollText />} title="No actions yet" description="The fleet is calm ☁️" />`

---

## 4.6 — Main Dashboard Page

**File:** [page.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/app/page.tsx)

**Purpose:** Orchestrator page that initializes WebSocket, wires data to store, and renders all 4 views.

**Initialization flow:**

```
1. useEffect (on mount):
   a. GET /api/pipelines → store.setPipelines(response.data)

2. useWebSocket({
     onMetric:     store.handleMetric,
     onPrediction: store.handlePrediction,
     onAction:     store.handleAction,
   })
   → Returns: { status, messageCount, isConnected }

3. Pass status/messageCount to Header's ConnectionIndicator

4. Render 4-section layout
```

**Layout:**

```
┌──────────────────────────────────────────────────────────┐
│                    <Header>                               │
├──────────────────────────────────────────────────────────┤
│                                                          │
│   <section id="fleet">                                   │
│     <FleetOverview onPipelineClick={handleNavigate} />   │
│   </section>                                             │
│                                                          │
├──────────────────────────────────────────────────────────┤
│                                                          │
│  ┌──────────────────────────┬───────────────────────┐    │
│  │  <section id="topology"> │  <section id="charts">│    │
│  │  <TopologyGraph />       │  <MetricCharts />     │    │
│  │  (60% width)             │  (40% width)          │    │
│  └──────────────────────────┴───────────────────────┘    │
│                                                          │
├──────────────────────────────────────────────────────────┤
│                                                          │
│   <section id="actions">                                 │
│     <ActionFeed maxItems={50} />                         │
│   </section>                                             │
│                                                          │
└──────────────────────────────────────────────────────────┘
```

**Chart container selection:** When user clicks a container in the topology graph or fleet overview, the `MetricCharts` component switches to display that container's metrics. Track `selectedContainerId` in local component state.

---

## Phase 4 — Verification Checklist

```bash
cd c:\Github\Pulse\Pulse\frontend
npm run dev

# With backend running (cd ../backend && uvicorn app.main:app --reload):

# 1. Fleet Overview
# Expected: Pipeline cards appear in responsive grid
# Expected: Cards show name, environment tag, container count, health dots
# Expected: Hover → card lifts with shadow
# Expected: Click → console.log or navigate to /pipeline/[id]

# 2. Topology Graph
# Expected: Pipeline nodes on left, container nodes on right
# Expected: Animated dashed edges connecting pipelines to containers
# Expected: Node colors update as predictions change (green/amber/red)
# Expected: MiniMap in bottom-right corner
# Expected: Zoom/fit controls work

# 3. Live Charts
# Expected: CPU, Memory, Network charts render with gradient fills
# Expected: Charts auto-update every 3 seconds with new data points
# Expected: Tooltips show exact values on hover
# Expected: X-axis shows timestamps (HH:mm:ss)

# 4. Action Feed
# Expected: Action cards appear when remediation occurs
# Expected: Cards color-coded by result (green/red/amber)
# Expected: New actions slide in at top
# Expected: Empty state shows "No actions yet" if no actions

# 5. Full dashboard
# Expected: All 4 sections render together without overlap
# Expected: Smooth scrolling between sections
# Expected: No console errors
```

---

# Phase 5: Drill-Down, Docker & Polish

**Objective:** Build the pipeline detail drill-down page, create the Docker production build, add loading/error states to all routes, responsive breakpoint handling, and final polish. After this phase, the dashboard is production-ready with a complete Docker container.

**Deliverables:**
- `src/components/PipelineDetail.tsx` — Drill-down view with container table + charts + filtered actions
- `src/app/pipeline/[id]/page.tsx` — Dynamic route for pipeline drill-down
- `src/app/loading.tsx` — Loading skeleton for main page
- `src/app/error.tsx` — Error boundary
- `src/hooks/useMediaQuery.ts` — Responsive breakpoint hook
- `Dockerfile` — Multi-stage production Docker build
- `docker-compose.yml` update — Add `pulse-dashboard` service

**Dependencies:** Phase 4 (all core views)

**Estimated time:** 5-6 hours

---

## 5.1 — Pipeline Detail View

**File:** [PipelineDetail.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/components/PipelineDetail.tsx)

**Props:**
```ts
interface PipelineDetailProps {
  pipelineId: string;
}
```

**Data source:** `useFleetStore().getPipeline(pipelineId)`

**4-section layout:**

### Section 1: Pipeline Header

```
┌──────────────────────────────────────────────────────┐
│  ← Back   │  Pipeline: dev-local  │  🟢 Healthy     │
│            │  Environment: dev     │  4 containers   │
│            │  Host: 192.168.1.50   │  Last: 3s ago   │
└──────────────────────────────────────────────────────┘
```

### Section 2: Container Table

| Column | Data | Width | Format |
|---|---|---|---|
| Name | `container_name` | 25% | Mono font |
| Health | `health` + `confidence` | 20% | `<StatusBadge>` |
| CPU | `last_metric.cpu_usage_pct` | 15% | `"72.4%"` with color coding |
| Memory | `last_metric.memory_usage_mb` | 15% | `"512 MB / 1024 MB"` |
| Last Updated | `last_updated` | 15% | `"3 seconds ago"` |
| Actions | Button | 10% | "View Charts" button |

**Row interactions:**
- Hover: subtle background highlight
- Click: selects container, shows charts below
- Danger state: red background tint on row

### Section 3: Selected Container Charts

`<MetricCharts containerId={selectedContainerId} pipelineId={pipelineId} />`

Only renders when a container is selected from the table.

### Section 4: Pipeline Actions

`<ActionFeed pipelineFilter={pipelineId} maxItems={30} />`

Shows only actions for this specific pipeline.

---

## 5.2 — Pipeline Detail Route

**File:** [page.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/app/pipeline/[id]/page.tsx)

```tsx
'use client';

import { useParams, useRouter } from 'next/navigation';
import PipelineDetail from '@/components/PipelineDetail';
import { useFleetStore } from '@/stores/fleetStore';

export default function PipelineDetailPage() {
  const params = useParams();
  const router = useRouter();
  const pipelineId = params.id as string;
  const pipeline = useFleetStore((state) => state.getPipeline(pipelineId));

  if (!pipeline) {
    return (
      <div className="flex flex-col items-center justify-center h-full">
        <p className="text-pulse-subtext text-lg">Pipeline not found</p>
        <button
          onClick={() => router.push('/')}
          className="mt-4 px-4 py-2 bg-pulse-primary rounded-lg text-white"
        >
          Back to Dashboard
        </button>
      </div>
    );
  }

  return <PipelineDetail pipelineId={pipelineId} />;
}
```

---

## 5.3 — Loading & Error States

**File:** [loading.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/app/loading.tsx)

```tsx
import { CardSkeleton, ChartSkeleton, FeedSkeleton } from '@/components/LoadingSkeleton';

export default function Loading() {
  return (
    <div className="space-y-6 animate-fade-in">
      {/* Fleet Overview skeleton — 4 shimmer cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <CardSkeleton key={i} />
        ))}
      </div>

      {/* Topology + Charts skeleton */}
      <div className="grid grid-cols-1 lg:grid-cols-5 gap-4">
        <div className="lg:col-span-3"><ChartSkeleton height={400} /></div>
        <div className="lg:col-span-2"><ChartSkeleton height={400} /></div>
      </div>

      {/* Action Feed skeleton */}
      <FeedSkeleton count={5} />
    </div>
  );
}
```

**File:** [error.tsx](file:///c:/Github/Pulse/Pulse/frontend/src/app/error.tsx)

```tsx
'use client';

export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="flex flex-col items-center justify-center h-full gap-4">
      <div className="text-pulse-danger text-6xl">⚠️</div>
      <h2 className="text-xl font-semibold text-pulse-text">Something went wrong</h2>
      <p className="text-pulse-subtext max-w-md text-center">{error.message}</p>
      <button
        onClick={reset}
        className="px-6 py-2 bg-pulse-primary text-white rounded-lg hover:bg-pulse-primary/90 transition-colors"
      >
        Try Again
      </button>
    </div>
  );
}
```

---

## 5.4 — Responsive Hook

**File:** [useMediaQuery.ts](file:///c:/Github/Pulse/Pulse/frontend/src/hooks/useMediaQuery.ts)

```ts
'use client';

import { useState, useEffect } from 'react';

/**
 * Custom hook for responsive breakpoint detection.
 *
 * Usage:
 *   const isMobile = useMediaQuery('(max-width: 768px)');
 *   const isDesktop = useMediaQuery('(min-width: 1024px)');
 */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(false);

  useEffect(() => {
    const mediaQuery = window.matchMedia(query);
    setMatches(mediaQuery.matches);

    const handler = (event: MediaQueryListEvent) => setMatches(event.matches);
    mediaQuery.addEventListener('change', handler);
    return () => mediaQuery.removeEventListener('change', handler);
  }, [query]);

  return matches;
}
```

**Use cases:**
- Collapse sidebar on mobile: `const isMobile = useMediaQuery('(max-width: 768px)')`
- Stack topology + charts vertically on tablet: `const isTablet = useMediaQuery('(max-width: 1024px)')`
- Adjust chart heights: `const isSmall = useMediaQuery('(max-height: 800px)')`

---

## 5.5 — Docker Production Build

**File:** [Dockerfile](file:///c:/Github/Pulse/Pulse/frontend/Dockerfile)

```dockerfile
# ══════════════════════════════════════════════════════
# Pulse Dashboard — Production Docker Image
# Multi-stage build: ~120 MB final image
# ══════════════════════════════════════════════════════

# ── Stage 1: Dependencies ──
FROM node:20-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --production=false

# ── Stage 2: Build ──
FROM node:20-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

# Build-time environment variables
ENV NEXT_PUBLIC_WS_URL=ws://pulse-backend:8000/ws
ENV NEXT_PUBLIC_API_URL=http://pulse-backend:8000/api

RUN npm run build

# ── Stage 3: Runtime ──
FROM node:20-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production

# Create non-root user for security
RUN addgroup --system --gid 1001 nodejs
RUN adduser --system --uid 1001 nextjs

# Copy standalone build output
COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs

EXPOSE 3000
ENV PORT 3000
ENV HOSTNAME "0.0.0.0"

CMD ["node", "server.js"]
```

**Image size breakdown:**
- Base (`node:20-alpine`): ~50 MB
- Application code + `.next/standalone`: ~60 MB
- Static assets: ~10 MB
- **Total: ~120 MB** (vs ~600 MB without standalone mode)

**Security:**
- Runs as non-root `nextjs` user
- No `node_modules` in final image (standalone bundles everything)
- No source code in final image

---

## 5.6 — Docker Compose Service

Add to `infrastructure/docker-compose.yml`:

```yaml
  # ── Pulse Dashboard (Next.js) ──
  pulse-dashboard:
    build:
      context: ../frontend
      dockerfile: Dockerfile
    environment:
      - NEXT_PUBLIC_WS_URL=ws://pulse-backend:8000/ws
      - NEXT_PUBLIC_API_URL=http://pulse-backend:8000/api
    ports:
      - "3000:3000"
    depends_on:
      - pulse-backend
    networks:
      - pulse-net
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://localhost:3000"]
      interval: 30s
      timeout: 5s
      retries: 3
```

**Service dependency chain:**
```
pulse-dashboard → pulse-backend → redis + timescaledb
```

---

## Phase 5 — Final Verification Checklist

```bash
# ═══════════════════════════════════════════════════════════════
# COMPLETE END-TO-END DASHBOARD TEST
# ═══════════════════════════════════════════════════════════════

cd c:\Github\Pulse\Pulse\frontend

# ── Development Mode ──
npm run dev
# Open http://localhost:3000

# 1. Fleet Overview
#    ✅ Pipeline cards in responsive grid
#    ✅ Cards show name, env tag, container count, health
#    ✅ Hover lift + click navigation

# 2. Topology Graph
#    ✅ Pipeline → container directed graph
#    ✅ Node colors match ML predictions
#    ✅ Animated dashed edges
#    ✅ MiniMap + zoom controls

# 3. Live Charts
#    ✅ CPU, Memory, Network auto-updating
#    ✅ Gradient fills, dark tooltips
#    ✅ Auto-scroll with new data

# 4. Action Feed
#    ✅ Color-coded action cards
#    ✅ Slide-in animation for new actions
#    ✅ Empty state when no actions

# 5. Pipeline Detail
#    ✅ /pipeline/[id] route loads
#    ✅ Container table with health states
#    ✅ Click container → shows charts
#    ✅ Pipeline-filtered action feed
#    ✅ Back button returns to dashboard

# 6. Loading / Error States
#    ✅ Loading skeleton displays on initial load
#    ✅ Error boundary catches component crashes
#    ✅ "Pipeline not found" shows for invalid IDs

# 7. Responsive
#    ✅ Grid reflows at md/lg/xl breakpoints
#    ✅ Sidebar collapses on mobile
#    ✅ Charts resize correctly

# ── Production Build ──
npm run build
# Expected: Build completes without errors
# Expected: .next/standalone directory created

# ── Docker Build ──
docker build -t pulse-dashboard .
# Expected: Image builds (~120 MB)

docker run -p 3000:3000 \
  -e NEXT_PUBLIC_WS_URL=ws://localhost:8000/ws \
  -e NEXT_PUBLIC_API_URL=http://localhost:8000/api \
  pulse-dashboard
# Open http://localhost:3000
# Expected: Dashboard renders from Docker container

# ── Full Stack (Docker Compose) ──
cd ../infrastructure
docker compose up -d
# Open http://localhost:3000
# Expected: Dashboard connects to backend via container networking
# Expected: Live data flows from agents → backend → dashboard
```

---

## Complete Data Flow Diagram

```mermaid
graph TD
    subgraph "Phase 1 — Foundation"
        NEXTJS["Next.js Project"]
        TAILWIND["Tailwind Config"]
        GLOBALS["globals.css"]
        ENV[".env.local"]
    end

    subgraph "Phase 2 — Data Layer"
        TYPES["types.ts"]
        CONSTANTS["constants.ts"]
        UTILS["utils.ts"]
        WS_HOOK["useWebSocket.ts"]
        STORE["fleetStore.ts"]
    end

    subgraph "Phase 3 — Layout"
        LAYOUT["layout.tsx"]
        SIDEBAR["Sidebar.tsx"]
        HEADER["Header.tsx"]
        CONN_IND["ConnectionIndicator.tsx"]
        STATUS["StatusBadge.tsx"]
    end

    subgraph "Phase 4 — Core Views"
        FLEET["FleetOverview.tsx"]
        TOPO["TopologyGraph.tsx"]
        CHARTS["MetricCharts.tsx"]
        FEED["ActionFeed.tsx"]
        MAIN["page.tsx (main)"]
    end

    subgraph "Phase 5 — Polish & Deploy"
        DETAIL["PipelineDetail.tsx"]
        DETAIL_PAGE["pipeline/[id]/page.tsx"]
        DOCKER["Dockerfile"]
        COMPOSE["docker-compose.yml"]
    end

    NEXTJS --> TAILWIND --> GLOBALS
    TYPES --> WS_HOOK
    TYPES --> STORE
    CONSTANTS --> FLEET
    CONSTANTS --> TOPO
    CONSTANTS --> CHARTS
    UTILS --> FEED
    WS_HOOK --> MAIN
    STORE --> MAIN
    STORE --> FLEET
    STORE --> TOPO
    STORE --> CHARTS
    STORE --> FEED
    LAYOUT --> SIDEBAR
    LAYOUT --> HEADER
    HEADER --> CONN_IND
    STATUS --> FLEET
    STATUS --> TOPO
    MAIN --> FLEET
    MAIN --> TOPO
    MAIN --> CHARTS
    MAIN --> FEED
    DETAIL --> CHARTS
    DETAIL --> FEED
    DETAIL_PAGE --> DETAIL
    DOCKER --> COMPOSE

    style MAIN fill:#e94560,stroke:#fff,color:#fff
    style STORE fill:#cba6f7,stroke:#1e1e2e,color:#1e1e2e
    style WS_HOOK fill:#f9e2af,stroke:#1e1e2e,color:#1e1e2e
    style FLEET fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style TOPO fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style CHARTS fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style FEED fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style DOCKER fill:#a6e3a1,stroke:#1e1e2e,color:#1e1e2e
```

---

## File Manifest — All 29 Files

| # | File Path | Phase | Type | Lines (est.) |
|---|---|---|---|---|
| 1 | `frontend/.env.local` | 1 | Config | 10 |
| 2 | `frontend/next.config.js` | 1 | Config | 25 |
| 3 | `frontend/tailwind.config.ts` | 1 | Design system | 90 |
| 4 | `frontend/src/app/globals.css` | 1 | Styles | 110 |
| 5 | `frontend/src/lib/types.ts` | 2 | Interfaces | 140 |
| 6 | `frontend/src/lib/constants.ts` | 2 | Constants | 80 |
| 7 | `frontend/src/lib/utils.ts` | 2 | Utilities | 60 |
| 8 | `frontend/src/hooks/useWebSocket.ts` | 2 | Hook | 120 |
| 9 | `frontend/src/stores/fleetStore.ts` | 2 | State store | 200 |
| 10 | `frontend/src/app/layout.tsx` | 3 | Layout | 35 |
| 11 | `frontend/src/components/Sidebar.tsx` | 3 | Navigation | 80 |
| 12 | `frontend/src/components/Header.tsx` | 3 | Header | 60 |
| 13 | `frontend/src/components/ConnectionIndicator.tsx` | 3 | Status widget | 50 |
| 14 | `frontend/src/components/StatusBadge.tsx` | 3 | Reusable badge | 40 |
| 15 | `frontend/src/components/LoadingSkeleton.tsx` | 3 | Loading UI | 60 |
| 16 | `frontend/src/components/EmptyState.tsx` | 3 | Empty state | 30 |
| 17 | `frontend/src/components/FleetOverview.tsx` | 4 | Fleet grid | 180 |
| 18 | `frontend/src/components/TopologyGraph.tsx` | 4 | React Flow graph | 250 |
| 19 | `frontend/src/styles/topology.css` | 4 | Graph styles | 45 |
| 20 | `frontend/src/components/MetricCharts.tsx` | 4 | Live charts | 220 |
| 21 | `frontend/src/components/ActionFeed.tsx` | 4 | Action log | 150 |
| 22 | `frontend/src/app/page.tsx` | 4 | Main dashboard | 100 |
| 23 | `frontend/src/components/PipelineDetail.tsx` | 5 | Drill-down | 200 |
| 24 | `frontend/src/app/pipeline/[id]/page.tsx` | 5 | Detail route | 40 |
| 25 | `frontend/src/app/loading.tsx` | 5 | Loading page | 30 |
| 26 | `frontend/src/app/error.tsx` | 5 | Error boundary | 30 |
| 27 | `frontend/src/hooks/useMediaQuery.ts` | 5 | Responsive hook | 25 |
| 28 | `frontend/Dockerfile` | 5 | Docker build | 40 |
| 29 | `infrastructure/docker-compose.yml` | 5 | Service addition | 15 |
| | | | **Total** | **~2,515** |

---

## Dependency Graph

```mermaid
graph TD
    subgraph "Foundation"
        TAILWIND["tailwind.config.ts"]
        GLOBALS["globals.css"]
        NEXT_CFG["next.config.js"]
    end

    subgraph "Data Layer"
        TYPES["types.ts"]
        CONSTS["constants.ts"]
        UTILS["utils.ts"]
        WS["useWebSocket.ts"]
        STORE["fleetStore.ts"]
    end

    subgraph "Layout"
        LAYOUT["layout.tsx"]
        SIDEBAR["Sidebar.tsx"]
        HEADER["Header.tsx"]
        CONN["ConnectionIndicator.tsx"]
        BADGE["StatusBadge.tsx"]
    end

    subgraph "Views"
        FLEET["FleetOverview.tsx"]
        TOPO["TopologyGraph.tsx"]
        CHARTS["MetricCharts.tsx"]
        FEED["ActionFeed.tsx"]
        PAGE["page.tsx"]
    end

    subgraph "Drill-Down"
        DETAIL["PipelineDetail.tsx"]
        DETAIL_RT["pipeline/[id]/page.tsx"]
    end

    TYPES --> WS
    TYPES --> STORE
    CONSTS --> FLEET
    CONSTS --> TOPO
    CONSTS --> CHARTS
    CONSTS --> FEED
    UTILS --> HEADER
    UTILS --> FEED
    UTILS --> FLEET

    WS --> PAGE
    STORE --> PAGE
    STORE --> FLEET
    STORE --> TOPO
    STORE --> CHARTS
    STORE --> FEED

    LAYOUT --> SIDEBAR
    LAYOUT --> HEADER
    HEADER --> CONN
    BADGE --> FLEET
    BADGE --> TOPO
    BADGE --> DETAIL

    PAGE --> FLEET
    PAGE --> TOPO
    PAGE --> CHARTS
    PAGE --> FEED

    DETAIL_RT --> DETAIL
    DETAIL --> CHARTS
    DETAIL --> FEED

    style PAGE fill:#e94560,stroke:#fff,color:#fff
    style STORE fill:#cba6f7,stroke:#1e1e2e,color:#1e1e2e
    style WS fill:#f9e2af,stroke:#1e1e2e,color:#1e1e2e
    style FLEET fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style TOPO fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style CHARTS fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style FEED fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
```

---

> [!TIP]
> **Quick Start — Fastest Path to a Running Dashboard:**
> ```bash
> cd frontend
> npx -y create-next-app@latest ./ --typescript --tailwind --eslint --app --src-dir --import-alias "@/*" --no-turbopack
> npm install reactflow recharts zustand lucide-react clsx date-fns
> npm run dev
> # Open http://localhost:3000
> ```

> [!IMPORTANT]
> **Key Success Metrics:**
> - WebSocket reconnection: **< 30 seconds** after backend restart
> - Metric update latency: **< 100ms** from backend broadcast to UI render
> - Rolling buffer: **200 points** per container (10 minutes at 3s intervals)
> - Chart rendering: **60 FPS** animation with 100 visible data points
> - Action feed: **< 50ms** render time for new action card with `animate-slide-in`
> - Docker image size: **< 150 MB** (standalone build)
> - Initial page load: **< 2 seconds** (dev mode)
> - Zero console errors in production build

> [!WARNING]
> **WebSocket Message Contract:** The frontend expects messages in the exact format:
> ```json
> { "type": "metric|prediction|action", "data": {...}, "timestamp": "..." }
> ```
> If the backend sends a different envelope shape, the `useWebSocket` hook's `switch` statement will hit the `default` case and log a warning. The dashboard will appear to receive no data.

> [!CAUTION]
> **Zustand `Map` Serialization:** JavaScript `Map` objects are NOT serializable to JSON. If you use browser DevTools or middleware that serializes Zustand state, `pipelines` and `containers` will appear as empty objects `{}`. Use the Zustand DevTools middleware with a custom serializer, or access the store programmatically via `useFleetStore.getState()`.
