'use client';

/**
 * Pulse Dashboard — Zustand Fleet State Store (v2 — Phase 3.4 Batched)
 *
 * Central state management for all fleet data. Handles high-velocity
 * WebSocket updates (~33 messages/sec for 10 containers, ~330/sec at 100)
 * with immutable state updates and rolling buffers.
 *
 * UPGRADE (Phase 3.4 — Project Afterburner):
 *   handleBatch() processes N WebSocket messages in a SINGLE set() call.
 *   Before: 330 individual set() calls/sec = 330 React reconciliation passes.
 *   After:  10 batch set() calls/sec = 10 React reconciliation passes.
 *
 * Store shape:
 *   pipelines   — Map<pipeline_id, PipelineState>  (live fleet data)
 *   actions     — ActionEvent[]                    (newest-first, max 500)
 *   lastUpdated — ISO timestamp of last metric
 *
 * All mutations happen through explicit action functions — no direct state
 * mutation. Zustand's shallow comparison handles React re-renders efficiently.
 */

import { create } from 'zustand';
import {
  HealthState,
  type ActionEvent,
  type ContainerState,
  type FleetHealth,
  type MetricPayload,
  type MetricPoint,
  type PipelineConfig,
  type PipelineState,
  type PredictionResult,
} from '@/lib/types';
import {
  MAX_ACTIONS,
  MAX_METRIC_BUFFER_SIZE,
} from '@/lib/constants';
import { aggregateHealth } from '@/lib/utils';

// ── Store Interface ───────────────────────────────────────────────────────────

interface FleetStore {
  // ── State ──
  pipelines:   Map<string, PipelineState>;
  actions:     ActionEvent[];
  lastUpdated: string | null;

  // ── Mutating Actions ──
  handleMetric:     (payload: MetricPayload)      => void;
  handlePrediction: (prediction: PredictionResult) => void;
  handleAction:     (action: ActionEvent)           => void;
  /** Phase 3.4: process a batch of WS messages in a single Zustand set() */
  handleBatch:      (messages: Array<
    | { type: 'metric';     data: MetricPayload }
    | { type: 'prediction'; data: PredictionResult }
    | { type: 'action';     data: ActionEvent }
  >) => void;
  setPipelines:     (configs: PipelineConfig[])    => void;

  // ── Selectors ──
  getPipeline:      (id: string)               => PipelineState | undefined;
  getContainer:     (pid: string, cid: string) => ContainerState | undefined;
  getAllContainers:  ()                         => ContainerState[];
  getRecentActions: (limit?: number)            => ActionEvent[];
  getFleetHealth:   ()                          => FleetHealth;
}

// ── Default Factories ─────────────────────────────────────────────────────────

function defaultPipelineState(pipeline_id: string): PipelineState {
  return {
    config: {
      pipeline_id,
      display_name:  pipeline_id,
      environment:   'development',
      host:          'unknown',
      port:          0,
      active:        true,
      created_at:    new Date().toISOString(),
    },
    containers:       new Map(),
    aggregate_health: HealthState.HEALTHY,
    container_count:  0,
    healthy_count:    0,
    transient_count:  0,
    danger_count:     0,
  };
}

function defaultContainerState(
  container_id: string,
  container_name: string,
): ContainerState {
  return {
    container_id,
    container_name,
    health:          HealthState.HEALTHY,
    confidence:      1.0,
    last_metric:     null,
    last_updated:    null,
    metrics_history: [],
  };
}

/** Recount health state distribution from a containers Map */
function recountHealth(containers: Map<string, ContainerState>): {
  healthy_count:  number;
  transient_count: number;
  danger_count:   number;
  container_count: number;
  aggregate_health: HealthState;
} {
  let healthy = 0, transient = 0, danger = 0;

  for (const c of containers.values()) {
    if (c.health === HealthState.HEALTHY)         healthy++;
    else if (c.health === HealthState.TRANSIENT_SPIKE) transient++;
    else if (c.health === HealthState.IMPENDING_CRASH) danger++;
  }

  return {
    healthy_count:    healthy,
    transient_count:  transient,
    danger_count:     danger,
    container_count:  containers.size,
    aggregate_health: aggregateHealth(containers),
  };
}

// ── Store Implementation ──────────────────────────────────────────────────────

export const useFleetStore = create<FleetStore>((set, get) => ({
  pipelines:   new Map(),
  actions:     [],
  lastUpdated: null,

  // ── handleMetric ──────────────────────────────────────────────────────────
  /**
   * Core data ingestion — called ~33 times/sec for 10 containers.
   * Must be fast: clone only affected pipeline and container Maps.
   *
   * Steps:
   *   1. Clone top-level pipelines Map (shallow)
   *   2. Get or auto-create the pipeline
   *   3. Get or auto-create the container
   *   4. Update last_metric and last_updated
   *   5. Build MetricPoint, append to history, trim to buffer size
   *   6. Recount health state distribution
   *   7. Set new state
   */
  handleMetric: (payload: MetricPayload) => {
    set(state => {
      const pipelines = new Map(state.pipelines);

      // Get or auto-create pipeline
      const pipeline: PipelineState = pipelines.get(payload.pipeline_id)
        ? { ...pipelines.get(payload.pipeline_id)! }
        : defaultPipelineState(payload.pipeline_id);

      // Clone containers Map for this pipeline
      const containers = new Map(pipeline.containers);

      // Get or auto-create container
      const container: ContainerState = containers.get(payload.container_id)
        ? { ...containers.get(payload.container_id)! }
        : defaultContainerState(payload.container_id, payload.container_name);

      // Update raw metric snapshot
      container.last_metric  = payload.metrics;
      container.last_updated = payload.timestamp;

      // Build and append MetricPoint for chart history
      const point: MetricPoint = {
        timestamp:  payload.timestamp,
        cpu:        payload.metrics.cpu_usage_pct,
        memory:     payload.metrics.memory_usage_mb,
        network_rx: payload.metrics.network_rx_bytes,
        network_tx: payload.metrics.network_tx_bytes,
      };

      const history = [...container.metrics_history, point];
      // Trim rolling buffer to MAX_METRIC_BUFFER_SIZE
      if (history.length > MAX_METRIC_BUFFER_SIZE) {
        history.splice(0, history.length - MAX_METRIC_BUFFER_SIZE);
      }
      container.metrics_history = history;

      // Write back
      containers.set(payload.container_id, container);

      // Recount health distribution across all containers in this pipeline
      const healthCounts = recountHealth(containers);
      pipelines.set(payload.pipeline_id, { ...pipeline, containers, ...healthCounts });

      return { pipelines, lastUpdated: payload.timestamp };
    });
  },

  // ── handlePrediction ──────────────────────────────────────────────────────
  /**
   * Update a container's health state from the ML classifier result.
   * Also recomputes the pipeline's aggregate health.
   */
  handlePrediction: (prediction: PredictionResult) => {
    set(state => {
      const pipelines = new Map(state.pipelines);
      const pipeline  = pipelines.get(prediction.pipeline_id);
      if (!pipeline) return {};  // Prediction before any metric — ignore

      const containers = new Map(pipeline.containers);
      const container  = containers.get(prediction.container_id);
      if (!container) return {};

      containers.set(prediction.container_id, {
        ...container,
        health:     prediction.state,
        confidence: prediction.confidence,
      });

      const healthCounts = recountHealth(containers);
      pipelines.set(prediction.pipeline_id, { ...pipeline, containers, ...healthCounts });

      return { pipelines };
    });
  },

  // ── handleBatch (Phase 3.4) ──────────────────────────────────────────────
  /**
   * Process a batch of WebSocket messages in a SINGLE Zustand set() call.
   *
   * Instead of N separate set() calls (one per message at 330/sec), this
   * collapses an entire 100ms window of messages into one immutable update.
   * Reduces React reconciliation from 330/sec to 10/sec.
   */
  handleBatch: (messages) => {
    set(state => {
      const pipelines   = new Map(state.pipelines);
      let   lastUpdated = state.lastUpdated;
      const newActions: ActionEvent[] = [];

      for (const message of messages) {
        if (message.type === 'metric') {
          const payload = message.data as MetricPayload;

          const pipeline: PipelineState = pipelines.get(payload.pipeline_id)
            ? { ...pipelines.get(payload.pipeline_id)! }
            : defaultPipelineState(payload.pipeline_id);

          const containers = new Map(pipeline.containers);
          const container: ContainerState = containers.get(payload.container_id)
            ? { ...containers.get(payload.container_id)! }
            : defaultContainerState(payload.container_id, payload.container_name);

          container.last_metric  = payload.metrics;
          container.last_updated = payload.timestamp;

          const point: MetricPoint = {
            timestamp:  payload.timestamp,
            cpu:        payload.metrics.cpu_usage_pct,
            memory:     payload.metrics.memory_usage_mb,
            network_rx: payload.metrics.network_rx_bytes,
            network_tx: payload.metrics.network_tx_bytes,
          };

          const history = [...container.metrics_history, point];
          if (history.length > MAX_METRIC_BUFFER_SIZE) {
            history.splice(0, history.length - MAX_METRIC_BUFFER_SIZE);
          }
          container.metrics_history = history;
          containers.set(payload.container_id, container);

          const healthCounts = recountHealth(containers);
          pipelines.set(payload.pipeline_id, { ...pipeline, containers, ...healthCounts });
          lastUpdated = payload.timestamp;

        } else if (message.type === 'prediction') {
          const prediction = message.data as PredictionResult;
          const pipeline  = pipelines.get(prediction.pipeline_id);
          if (!pipeline) continue;

          const containers = new Map(pipeline.containers);
          const container  = containers.get(prediction.container_id);
          if (!container) continue;

          containers.set(prediction.container_id, {
            ...container,
            health:     prediction.state,
            confidence: prediction.confidence,
          });

          const healthCounts = recountHealth(containers);
          pipelines.set(prediction.pipeline_id, { ...pipeline, containers, ...healthCounts });

        } else if (message.type === 'action') {
          newActions.push(message.data as ActionEvent);
        }
      }

      // Prepend new actions (newest-first), cap at MAX_ACTIONS
      const actions = newActions.length > 0
        ? [...newActions, ...state.actions].slice(0, MAX_ACTIONS)
        : state.actions;

      return { pipelines, lastUpdated, actions };
    });
  },

  // ── handleAction ─────────────────────────────────────────────────────────
  /**
   * Prepend new action to the feed (newest-first), capped at MAX_ACTIONS.
   * Still available for direct use (e.g. from REST API polling).
   */
  handleAction: (action: ActionEvent) => {
    set(state => ({
      actions: [action, ...state.actions].slice(0, MAX_ACTIONS),
    }));
  },

  // ── setPipelines ─────────────────────────────────────────────────────────
  /**
   * Initialise pipeline configs from REST GET /api/pipelines.
   * Called once on page load. Preserves existing container state if the
   * pipeline is already known (WebSocket data may have arrived first).
   */
  setPipelines: (configs: PipelineConfig[]) => {
    set(state => {
      const pipelines = new Map(state.pipelines);

      for (const config of configs) {
        const existing = pipelines.get(config.pipeline_id);
        if (existing) {
          // Update config, keep containers & counts
          pipelines.set(config.pipeline_id, { ...existing, config });
        } else {
          pipelines.set(config.pipeline_id, {
            ...defaultPipelineState(config.pipeline_id),
            config,
          });
        }
      }

      return { pipelines };
    });
  },

  // ── Selectors ─────────────────────────────────────────────────────────────

  getPipeline: (id) => get().pipelines.get(id),

  getContainer: (pid, cid) => get().pipelines.get(pid)?.containers.get(cid),

  getAllContainers: () => {
    const all: ContainerState[] = [];
    for (const pipeline of get().pipelines.values()) {
      all.push(...pipeline.containers.values());
    }
    return all;
  },

  getRecentActions: (limit = 50) => get().actions.slice(0, limit),

  getFleetHealth: (): FleetHealth => {
    let total = 0, healthy = 0, transient = 0, danger = 0;
    for (const pipeline of get().pipelines.values()) {
      total    += pipeline.container_count;
      healthy  += pipeline.healthy_count;
      transient += pipeline.transient_count;
      danger   += pipeline.danger_count;
    }
    return { total, healthy, transient, danger };
  },
}));
