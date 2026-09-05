// ══════════════════════════════════════════════════════════════
// Pulse Dashboard — Zustand Fleet State Store
//
// Central state management for all fleet data.
// Handles high-velocity WebSocket updates (~33 messages/sec for
// 10 containers) with immutable state updates and rolling buffers.
//
// Key design decisions:
// - Map<string, PipelineState> for O(1) pipeline lookups
// - Rolling buffer with splice() for fixed-size metric history
// - Worst-state-wins health aggregation
// - Newest-first action feed with MAX_ACTIONS cap
// ══════════════════════════════════════════════════════════════

import { create } from 'zustand';
import {
  HealthState,
  MetricPayload,
  PredictionResult,
  ActionEvent,
  PipelineConfig,
  PipelineState,
  ContainerState,
  MetricPoint,
} from '@/lib/types';
import {
  aggregateHealth,
  countHealthStates,
} from '@/lib/utils';
import { MAX_METRIC_BUFFER_SIZE, MAX_ACTIONS } from '@/lib/constants';

// ── Store Shape ──

interface FleetStore {
  // ── State ──
  pipelines: Map<string, PipelineState>;   // pipeline_id → full pipeline state
  actions: ActionEvent[];                   // newest-first, capped at MAX_ACTIONS
  lastUpdated: string | null;              // ISO timestamp of last metric received

  // ── Actions (called by WebSocket handlers in page.tsx) ──

  /** Process incoming metric data — updates container's last_metric and history buffer */
  handleMetric: (payload: MetricPayload) => void;

  /** Process ML prediction — updates container's health state and confidence */
  handlePrediction: (prediction: PredictionResult) => void;

  /** Process autonomous action event — prepends to action feed */
  handleAction: (action: ActionEvent) => void;

  /** Initialize pipelines from REST API response on page load */
  setPipelines: (configs: PipelineConfig[]) => void;

  // ── Selectors ──

  getPipeline: (id: string) => PipelineState | undefined;
  getContainer: (pipelineId: string, containerId: string) => ContainerState | undefined;
  getAllContainers: () => ContainerState[];
  getRecentActions: (limit?: number) => ActionEvent[];
  getFleetHealth: () => {
    total: number;
    healthy: number;
    transient: number;
    danger: number;
  };
}

// ── Helper: Create a new default ContainerState ──

function createDefaultContainer(
  containerId: string,
  containerName: string,
  pipelineId: string
): ContainerState {
  return {
    container_id: containerId,
    container_name: containerName,
    pipeline_id: pipelineId,
    health: HealthState.HEALTHY,
    confidence: 1.0,
    last_metric: null,
    last_updated: new Date().toISOString(),
    metrics_history: [],
  };
}

// ── Helper: Create a new default PipelineState ──

function createDefaultPipeline(pipelineId: string): PipelineState {
  return {
    config: {
      pipeline_id: pipelineId,
      display_name: pipelineId,     // Use ID as name until REST API provides it
      environment: 'development',
      host: 'localhost',
      port: 0,
      socket_path: '',
      is_active: true,
    },
    containers: new Map(),
    aggregate_health: HealthState.HEALTHY,
    container_count: 0,
    healthy_count: 0,
    transient_count: 0,
    danger_count: 0,
  };
}

// ── Zustand Store ──

export const useFleetStore = create<FleetStore>((set, get) => ({
  pipelines: new Map(),
  actions: [],
  lastUpdated: null,

  // ────────────────────────────────────────────────────────────
  // handleMetric — called ~33×/sec for 10 containers
  // Must be fast: O(1) operations only
  // ────────────────────────────────────────────────────────────
  handleMetric: (payload: MetricPayload) => {
    set((state) => {
      // Clone the top-level Map (shallow immutable update)
      const newPipelines = new Map(state.pipelines);

      // Get or auto-create the pipeline
      let pipeline = newPipelines.get(payload.pipeline_id);
      if (!pipeline) {
        pipeline = createDefaultPipeline(payload.pipeline_id);
      }

      // Clone the containers Map
      const newContainers = new Map(pipeline.containers);

      // Get or auto-create the container
      let container = newContainers.get(payload.container_id);
      if (!container) {
        container = createDefaultContainer(
          payload.container_id,
          payload.container_name,
          payload.pipeline_id
        );
      }

      // Build the new metric history point
      const newPoint: MetricPoint = {
        timestamp:  payload.timestamp,
        cpu:        payload.metrics.cpu_usage_pct,
        memory:     payload.metrics.memory_usage_mb,
        network_rx: payload.metrics.network_rx_bytes,
        network_tx: payload.metrics.network_tx_bytes,
      };

      // Append to rolling buffer, drop oldest if over the limit
      const newHistory = [...container.metrics_history, newPoint];
      if (newHistory.length > MAX_METRIC_BUFFER_SIZE) {
        newHistory.splice(0, newHistory.length - MAX_METRIC_BUFFER_SIZE);
      }

      // Update the container (immutable)
      const updatedContainer: ContainerState = {
        ...container,
        last_metric:     payload.metrics,
        last_updated:    payload.timestamp,
        metrics_history: newHistory,
      };

      newContainers.set(payload.container_id, updatedContainer);

      // Recompute pipeline health aggregates
      const { healthy, transient, danger } = countHealthStates(newContainers);
      const updatedPipeline: PipelineState = {
        ...pipeline,
        containers:       newContainers,
        aggregate_health: aggregateHealth(newContainers),
        container_count:  newContainers.size,
        healthy_count:    healthy,
        transient_count:  transient,
        danger_count:     danger,
      };

      newPipelines.set(payload.pipeline_id, updatedPipeline);

      return {
        pipelines:   newPipelines,
        lastUpdated: payload.timestamp,
      };
    });
  },

  // ────────────────────────────────────────────────────────────
  // handlePrediction — updates health state + confidence
  // ────────────────────────────────────────────────────────────
  handlePrediction: (prediction: PredictionResult) => {
    set((state) => {
      const pipeline = state.pipelines.get(prediction.pipeline_id);
      if (!pipeline) return {}; // Pipeline not yet registered — skip

      const container = pipeline.containers.get(prediction.container_id);
      if (!container) return {}; // Container not yet seen — skip

      const newContainers = new Map(pipeline.containers);
      newContainers.set(prediction.container_id, {
        ...container,
        health:     prediction.state,
        confidence: prediction.confidence,
      });

      // Recompute pipeline health aggregates
      const { healthy, transient, danger } = countHealthStates(newContainers);
      const newPipelines = new Map(state.pipelines);
      newPipelines.set(prediction.pipeline_id, {
        ...pipeline,
        containers:       newContainers,
        aggregate_health: aggregateHealth(newContainers),
        healthy_count:    healthy,
        transient_count:  transient,
        danger_count:     danger,
      });

      return { pipelines: newPipelines };
    });
  },

  // ────────────────────────────────────────────────────────────
  // handleAction — prepend to action feed, cap at MAX_ACTIONS
  // ────────────────────────────────────────────────────────────
  handleAction: (action: ActionEvent) => {
    set((state) => ({
      actions: [action, ...state.actions].slice(0, MAX_ACTIONS),
    }));
  },

  // ────────────────────────────────────────────────────────────
  // setPipelines — called once on page load from REST API
  // ────────────────────────────────────────────────────────────
  setPipelines: (configs: PipelineConfig[]) => {
    set((state) => {
      const newPipelines = new Map(state.pipelines);

      for (const config of configs) {
        const existing = newPipelines.get(config.pipeline_id);
        if (existing) {
          // Update config but preserve existing container data
          newPipelines.set(config.pipeline_id, { ...existing, config });
        } else {
          // New pipeline — create empty state
          newPipelines.set(config.pipeline_id, {
            config,
            containers:       new Map(),
            aggregate_health: HealthState.HEALTHY,
            container_count:  0,
            healthy_count:    0,
            transient_count:  0,
            danger_count:     0,
          });
        }
      }

      return { pipelines: newPipelines };
    });
  },

  // ── Selectors ──

  getPipeline: (id: string) => get().pipelines.get(id),

  getContainer: (pipelineId: string, containerId: string) =>
    get().pipelines.get(pipelineId)?.containers.get(containerId),

  getAllContainers: () => {
    const all: ContainerState[] = [];
    for (const pipeline of get().pipelines.values()) {
      for (const container of pipeline.containers.values()) {
        all.push(container);
      }
    }
    return all;
  },

  getRecentActions: (limit = 50) => get().actions.slice(0, limit),

  getFleetHealth: () => {
    let total = 0, healthy = 0, transient = 0, danger = 0;
    for (const pipeline of get().pipelines.values()) {
      healthy  += pipeline.healthy_count;
      transient += pipeline.transient_count;
      danger   += pipeline.danger_count;
      total    += pipeline.container_count;
    }
    return { total, healthy, transient, danger };
  },
}));
