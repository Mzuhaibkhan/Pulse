/**
 * Pulse Dashboard — TypeScript Type Definitions
 *
 * Single source of truth for ALL data shapes flowing through the dashboard.
 * Every WebSocket message, REST API response, and client-side state is typed here.
 *
 * CRITICAL: HealthState numeric values MUST match the ML classifier output.
 * The backend sends integers; the frontend maps them to colors and labels.
 */

// ── ML Health States ────────────────────────────────────────────────────────

export enum HealthState {
  HEALTHY          = 0,  // Normal operating range — green
  TRANSIENT_SPIKE  = 1,  // High CPU, recovers naturally — amber
  IMPENDING_CRASH  = 2,  // Sustained exhaustion, failure within 3 min — red
}

// ── WebSocket Connection ─────────────────────────────────────────────────────

export type ConnectionStatus = 'connecting' | 'connected' | 'disconnected' | 'error';

// ── Backend Data Shapes (must match Layer 2 Pydantic schemas exactly) ────────

/** Raw metric values from the C++ telemetry agent */
export interface MetricData {
  cpu_usage_pct:    number;   // 0.0–100.0
  memory_usage_mb:  number;   // Megabytes used
  memory_limit_mb:  number;   // Container memory limit
  memory_usage_pct: number;   // 0.0–100.0
  disk_read_bytes:  number;
  disk_write_bytes: number;
  network_rx_bytes: number;
  network_tx_bytes: number;
  tcp_connections:  number;
  packet_drops:     number;
  pids_current:     number;
}

/** WebSocket "metric" message payload */
export interface MetricPayload {
  pipeline_id:    string;
  container_id:   string;
  container_name: string;
  timestamp:      string;    // ISO 8601 UTC
  metrics:        MetricData;
}

/** WebSocket "prediction" message payload */
export interface PredictionResult {
  pipeline_id:  string;
  container_id: string;
  timestamp:    string;
  state:        HealthState;
  confidence:   number;      // 0.0–1.0 probability for the predicted class
  features: {
    cpu_1m_avg:    number;
    cpu_5m_avg:    number;
    mem_30s_delta: number;
    net_rx_1m_std: number;
    cpu_mem_ratio: number;
  };
}

/** WebSocket "action" message payload */
export interface ActionEvent {
  pipeline_id:     string;
  container_id:    string;
  container_name:  string;
  action_type:     string;   // e.g. "RESTART_CONTAINER", "SCALE_UP"
  result:          string;   // "success" | "failed" | "suppressed" | "cooldown"
  confidence:      number;
  cooldown_ttl_sec: number;
  timestamp:       string;
  details?:        string;   // Optional human-readable result message
}

/** Envelope wrapping all WebSocket messages from the backend */
export interface WSMessage {
  type:      'metric' | 'prediction' | 'action';
  data:      MetricPayload | PredictionResult | ActionEvent;
  timestamp: string;
}

// ── REST API Shapes ──────────────────────────────────────────────────────────

/** Pipeline registration — returned by GET /api/pipelines */
export interface PipelineConfig {
  pipeline_id:   string;
  display_name:  string;
  environment:   'production' | 'staging' | 'development' | string;
  host:          string;
  port:          number;
  active:        boolean;
  created_at:    string;
}

// ── Client-Side Aggregation (computed state, not from backend) ───────────────

/** Single point in a time-series chart buffer */
export interface MetricPoint {
  timestamp:  string;   // ISO 8601 — used as chart x-axis key
  cpu:        number;   // cpu_usage_pct
  memory:     number;   // memory_usage_mb
  network_rx: number;   // network_rx_bytes
  network_tx: number;   // network_tx_bytes
}

/** Per-container aggregated state maintained by Zustand */
export interface ContainerState {
  container_id:    string;
  container_name:  string;
  health:          HealthState;
  confidence:      number;
  last_metric:     MetricData | null;
  last_updated:    string | null;            // ISO timestamp
  metrics_history: MetricPoint[];            // Rolling buffer, max 200 points
}

/** Per-pipeline aggregated state maintained by Zustand */
export interface PipelineState {
  config:            PipelineConfig;
  containers:        Map<string, ContainerState>;   // container_id → state
  aggregate_health:  HealthState;
  container_count:   number;
  healthy_count:     number;
  transient_count:   number;
  danger_count:      number;
}

/** Custom data payload for React Flow topology nodes */
export interface TopologyNodeData {
  label:           string;
  type:            'pipeline' | 'container';
  health:          HealthState;
  environment?:    string;        // pipeline nodes only
  container_count?: number;       // pipeline nodes only
  cpu?:            number;        // container nodes only
  memory?:         number;        // container nodes only
  confidence?:     number;        // container nodes only
}

/** Fleet-wide health aggregation for the header summary */
export interface FleetHealth {
  total:     number;
  healthy:   number;
  transient: number;
  danger:    number;
}
