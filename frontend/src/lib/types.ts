// ══════════════════════════════════════════════════════════════
// Pulse Dashboard — TypeScript Type Definitions
// Single source of truth for all data shapes flowing through
// the dashboard. Every WebSocket message, REST API response,
// and client-side aggregation is typed here.
// ══════════════════════════════════════════════════════════════

// ── Health States (MUST match ML classifier output integers) ──

/**
 * Numeric health state from the ML classifier.
 * These values MUST match the `system_state` column from the model.
 */
export enum HealthState {
  HEALTHY = 0,          // Normal operating range — green
  TRANSIENT_SPIKE = 1,  // High CPU, expected to recover naturally — amber
  IMPENDING_CRASH = 2,  // Sustained exhaustion, failure within ~3 min — red
}

export type HealthStateLabel = 'HEALTHY' | 'TRANSIENT_SPIKE' | 'IMPENDING_CRASH';

// ── Metric Payload (from WebSocket "metric" message) ──

/**
 * Raw metric values collected by the C++ agent from Docker cgroups/netlink.
 */
export interface MetricData {
  cpu_usage_pct: number;        // CPU utilization 0-100%
  memory_usage_mb: number;      // Memory used in MB
  memory_limit_mb: number;      // Container memory limit in MB
  disk_read_bytes: number;      // Disk read bytes since last sample
  disk_write_bytes: number;     // Disk write bytes since last sample
  network_rx_bytes: number;     // Network bytes received since last sample
  network_tx_bytes: number;     // Network bytes transmitted since last sample
  tcp_connections: number;      // Active TCP connections
  packet_drops: number;         // Network packet drops since last sample
}

/**
 * WebSocket "metric" message — one per container per 3-second interval.
 */
export interface MetricPayload {
  pipeline_id: string;          // Owning pipeline identifier
  container_id: string;         // Docker container ID (full 64-char hex)
  container_name: string;       // Human-readable container name
  timestamp: string;            // ISO 8601 timestamp of collection
  metrics: MetricData;          // Raw metric values
}

// ── Prediction Result (from WebSocket "prediction" message) ──

/**
 * ML classifier output — health state prediction for a container.
 */
export interface PredictionResult {
  pipeline_id: string;
  container_id: string;
  container_name: string;
  state: HealthState;                    // Predicted health state (0/1/2)
  state_label: HealthStateLabel;         // Human-readable state name
  confidence: number;                    // Classifier confidence 0.0–1.0
  features: {
    cpu_1m_avg: number;                  // 1-minute CPU moving average
    cpu_5m_avg: number;                  // 5-minute CPU moving average
    mem_30s_delta: number;               // Memory growth rate over 30s
    net_rx_1m_std: number;               // Network Rx standard deviation over 1m
    cpu_mem_ratio: number;               // CPU × memory ratio feature
  };
}

// ── Action Event (from WebSocket "action" message) ──

/**
 * Autonomous remediation action taken by the orchestrator.
 */
export interface ActionEvent {
  pipeline_id: string;
  container_id: string;
  container_name: string;
  timestamp: string;                     // ISO 8601 timestamp
  action_type: 'restart' | 'scale_up' | 'scale_down';
  confidence: number;                    // ML confidence that triggered this action
  prediction_state: HealthState;         // State that triggered this action
  result: 'success' | 'failed' | 'suppressed';
  error_message: string | null;          // Error details if result === 'failed'
  cooldown_set: boolean;                 // Whether a cooldown was applied
  cooldown_ttl_sec: number;              // Cooldown duration in seconds
}

// ── WebSocket Message Envelope ──

/**
 * Wrapper for all WebSocket messages from the Pulse backend.
 * The `type` field determines how to parse `data`.
 */
export interface WSMessage {
  type: 'metric' | 'prediction' | 'action';
  data: MetricPayload | PredictionResult | ActionEvent;
  timestamp: string;
}

// ── Pipeline Registry (from REST API GET /api/pipelines) ──

/**
 * Pipeline registration from the backend registry.
 */
export interface PipelineConfig {
  pipeline_id: string;          // Unique pipeline identifier
  display_name: string;         // Human-readable name for UI
  environment: string;          // 'production' | 'staging' | 'development'
  host: string;                 // Hostname/IP where the Docker daemon runs
  port: number;                 // Docker daemon port
  socket_path: string;          // Unix socket path (alternative to host:port)
  is_active: boolean;           // Whether this pipeline is currently monitored
}

// ── Client-Side State Aggregations ──

/**
 * Single data point for time-series charts.
 * Extracted from MetricPayload and stored in a rolling buffer.
 */
export interface MetricPoint {
  timestamp: string;        // ISO 8601 timestamp
  cpu: number;              // CPU utilization %
  memory: number;           // Memory usage MB
  network_rx: number;       // Network receive bytes
  network_tx: number;       // Network transmit bytes
}

/**
 * Client-side container state — aggregates live data + history.
 */
export interface ContainerState {
  container_id: string;
  container_name: string;
  pipeline_id: string;
  health: HealthState;              // Current ML-predicted health state
  confidence: number;               // Current prediction confidence
  last_metric: MetricData | null;   // Most recent raw metrics
  last_updated: string;             // ISO timestamp of last update
  metrics_history: MetricPoint[];   // Rolling buffer (last 200 points = ~10 min)
}

/**
 * Client-side pipeline state — aggregates all containers.
 */
export interface PipelineState {
  config: PipelineConfig;
  containers: Map<string, ContainerState>;  // container_id → state
  aggregate_health: HealthState;            // Worst-state-wins across all containers
  container_count: number;
  healthy_count: number;
  transient_count: number;
  danger_count: number;
}

// ── React Flow Node Data ──

/**
 * Data payload for React Flow topology graph nodes.
 */
export interface TopologyNodeData {
  label: string;
  type: 'pipeline' | 'container';
  health: HealthState;
  environment?: string;          // Pipeline nodes only
  container_count?: number;      // Pipeline nodes only
  cpu?: number;                  // Container nodes only
  memory?: number;               // Container nodes only
  confidence?: number;           // Container nodes only
}

// ── Connection Status ──

export type ConnectionStatus = 'connecting' | 'connected' | 'disconnected' | 'error';
