'use client';

/**
 * Pulse Dashboard — WebSocket Connection Hook (v2 — Phase 3.4 Throttled)
 *
 * Manages the persistent WebSocket connection to the Pulse backend.
 * This is the ONLY data ingestion point — all telemetry, predictions,
 * and action events arrive through this single channel.
 *
 * UPGRADE (Phase 3.4 — Project Afterburner):
 *   BEFORE: Every WebSocket message triggered an immediate Zustand set().
 *           At 330 msgs/sec, this caused 330 React reconciliation passes/sec,
 *           saturating the JS main thread and dropping below 60 FPS.
 *   AFTER:  Messages are buffered in a local array and flushed to the store
 *           at a fixed 100ms interval via setInterval (10 Hz flush rate).
 *           Zustand receives a single batch update per 100ms, triggering
 *           exactly 10 reconciliation passes/sec instead of 330.
 *
 *   Implementation:
 *     - messageBuffer: WebSocketMessage[] accumulates messages between flushes
 *     - flushToStore() drains the buffer and calls store.handleBatch(batch)
 *     - setInterval(flushToStore, FLUSH_INTERVAL_MS) runs at 10 Hz
 *     - The flush timer is created after connection and cleared on disconnect/unmount
 *
 *   Expected improvements:
 *     - Zustand set() calls: 330/sec → 10/sec (batched)
 *     - React reconciliation: 10 passes/sec instead of 330
 *     - UI remains at 60 FPS even at 330 msgs/sec (100ms batch cadence)
 *
 * Unchanged features:
 *   - Exponential backoff reconnect: 1s → 2s → 4s → 8s → 16s → 30s (cap)
 *   - Callback refs: stable references prevent reconnect on parent re-renders
 *   - Guard against duplicate connections via readyState check
 *   - Retry counter resets to 0 on each successful connection
 *   - Manual connect/disconnect controls
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import type { MetricPayload, PredictionResult, ActionEvent, ConnectionStatus } from '@/lib/types';
import { WS_URL, WS_MAX_RETRY_DELAY_MS } from '@/lib/constants';
import { useFleetStore } from '@/stores/fleetStore';

// ── Batching configuration ─────────────────────────────────────────────────────
/**
 * Flush interval in milliseconds.
 * 100ms = 10 Hz flush rate — sufficient for smooth 60 FPS UI at any message rate.
 * Lowering this (e.g. 50ms = 20 Hz) increases responsiveness but costs more CPU.
 * Raising this (e.g. 200ms = 5 Hz) reduces CPU but cards feel slightly laggy.
 */
const FLUSH_INTERVAL_MS = 100;

// ── Message type ──────────────────────────────────────────────────────────────
type WebSocketMessage =
  | { type: 'metric';     data: MetricPayload }
  | { type: 'prediction'; data: PredictionResult }
  | { type: 'action';     data: ActionEvent };

// ── Hook Interface ────────────────────────────────────────────────────────────

interface UseWebSocketOptions {
  autoReconnect?: boolean;   // default: true
  maxRetries?:    number;    // default: Infinity
}

interface UseWebSocketReturn {
  status:       ConnectionStatus;
  messageCount: number;
  connect:      () => void;
  disconnect:   () => void;
  isConnected:  boolean;
}

// ── Implementation ────────────────────────────────────────────────────────────

export function useWebSocket(options: UseWebSocketOptions = {}): UseWebSocketReturn {
  const {
    autoReconnect = true,
    maxRetries    = Infinity,
  } = options;

  const [status,       setStatus]       = useState<ConnectionStatus>('disconnected');
  const [messageCount, setMessageCount] = useState(0);

  // ── Refs — stable across re-renders ─────────────────────────────────────
  const wsRef          = useRef<WebSocket | null>(null);
  const retriesRef     = useRef(0);
  const timerRef       = useRef<ReturnType<typeof setTimeout>  | null>(null);
  const flushTimerRef  = useRef<ReturnType<typeof setInterval> | null>(null);
  const unmountRef     = useRef(false);

  // ── Phase 3.4: Message buffer ──────────────────────────────────────────
  // Accumulates incoming messages between 100ms flush cycles.
  // Using a ref (not state) — mutations never cause re-renders.
  const messageBuffer = useRef<WebSocketMessage[]>([]);

  // ── Store batch handler (stable ref, avoids re-connection) ────────────
  const handleBatchRef = useRef(useFleetStore.getState().handleBatch);
  // Keep ref current without causing reconnect
  useEffect(() => {
    handleBatchRef.current = useFleetStore.getState().handleBatch;
  });

  // ── Reconnection delay formula ───────────────────────────────────────────
  const getRetryDelay = (attempt: number): number =>
    Math.min(1000 * Math.pow(2, attempt), WS_MAX_RETRY_DELAY_MS);

  // ── Phase 3.4: Batch flush function ───────────────────────────────────
  // Called every FLUSH_INTERVAL_MS. Drains the buffer and calls handleBatch
  // once with all accumulated messages — one Zustand set() per 100ms.
  const flushToStore = useCallback(() => {
    if (messageBuffer.current.length === 0) return;
    const batch = messageBuffer.current.splice(0);  // drain atomically
    setMessageCount(c => c + batch.length);
    try {
      handleBatchRef.current(batch);
    } catch (err) {
      console.error('[WebSocket] Batch flush failed:', err);
    }
  }, []);

  // ── Core connect function ────────────────────────────────────────────────
  const connect = useCallback(() => {
    // Guard: don't open a second connection if one is already OPEN or CONNECTING
    if (
      wsRef.current &&
      (wsRef.current.readyState === WebSocket.OPEN ||
       wsRef.current.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }

    setStatus('connecting');
    console.log(`[WebSocket] Connecting to ${WS_URL}... (attempt ${retriesRef.current + 1})`);

    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => {
      if (unmountRef.current) return;
      retriesRef.current = 0;   // Reset backoff counter on successful connection
      setStatus('connected');
      console.log('[WebSocket] Connected ✅');

      // Phase 3.4: Start the batch flush timer on successful connection
      if (flushTimerRef.current) clearInterval(flushTimerRef.current);
      flushTimerRef.current = setInterval(flushToStore, FLUSH_INTERVAL_MS);
    };

    ws.onmessage = (event: MessageEvent) => {
      if (unmountRef.current) return;

      try {
        const message = JSON.parse(event.data as string) as WebSocketMessage;

        // Phase 3.4: buffer the message instead of immediately calling the store.
        // The flush timer will drain this buffer every 100ms.
        if (
          message.type === 'metric' ||
          message.type === 'prediction' ||
          message.type === 'action'
        ) {
          messageBuffer.current.push(message);
        } else {
          console.warn('[WebSocket] Unknown message type:', (message as { type: string }).type);
        }
      } catch (err) {
        // JSON parse errors should NEVER crash the app — just log and continue
        console.error('[WebSocket] Failed to parse message:', err, event.data);
      }
    };

    ws.onclose = (event: CloseEvent) => {
      if (unmountRef.current) return;
      setStatus('disconnected');
      console.log(`[WebSocket] Disconnected (code=${event.code}, clean=${event.wasClean})`);

      // Stop the flush timer when disconnected — nothing to flush
      if (flushTimerRef.current) {
        clearInterval(flushTimerRef.current);
        flushTimerRef.current = null;
      }
      // Drain any remaining buffered messages before giving up
      flushToStore();

      // Schedule reconnect with exponential backoff
      if (autoReconnect && retriesRef.current < maxRetries) {
        const delay = getRetryDelay(retriesRef.current);
        retriesRef.current += 1;
        console.log(`[WebSocket] Reconnecting in ${delay}ms (attempt ${retriesRef.current})...`);
        timerRef.current = setTimeout(() => {
          if (!unmountRef.current) connect();
        }, delay);
      }
    };

    ws.onerror = () => {
      if (unmountRef.current) return;
      setStatus('error');
      console.error('[WebSocket] Connection error');
      // onclose will fire after onerror — reconnect logic lives there
    };
  }, [autoReconnect, maxRetries, flushToStore]); // Stable: only options that change reconnect behavior

  // ── Manual disconnect ────────────────────────────────────────────────────
  const disconnect = useCallback(() => {
    // Cancel any pending reconnect timer
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    // Stop the flush timer
    if (flushTimerRef.current) {
      clearInterval(flushTimerRef.current);
      flushTimerRef.current = null;
    }
    // Drain remaining buffer before closing
    flushToStore();

    if (wsRef.current) {
      wsRef.current.close(1000, 'Manual disconnect');
      wsRef.current = null;
    }
    setStatus('disconnected');
    retriesRef.current = 0;
  }, [flushToStore]);

  // ── Lifecycle ────────────────────────────────────────────────────────────
  useEffect(() => {
    unmountRef.current = false;
    connect();

    return () => {
      // Clean up on unmount — stop flush timer, prevent state updates
      unmountRef.current = true;
      if (timerRef.current)   clearTimeout(timerRef.current);
      if (flushTimerRef.current) clearInterval(flushTimerRef.current);
      if (wsRef.current) wsRef.current.close(1000, 'Component unmounted');
    };
  }, [connect]);

  return {
    status,
    messageCount,
    connect,
    disconnect,
    isConnected: status === 'connected',
  };
}
