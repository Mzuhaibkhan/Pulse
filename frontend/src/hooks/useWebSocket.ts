'use client';

/**
 * Pulse Dashboard — WebSocket Connection Hook
 *
 * Manages the persistent WebSocket connection to the Pulse backend.
 * This is the ONLY data ingestion point — all telemetry, predictions,
 * and action events arrive through this single channel.
 *
 * Features:
 *   - Exponential backoff reconnect: 1s → 2s → 4s → 8s → 16s → 30s (cap)
 *   - Callback refs: stable references prevent reconnect on parent re-renders
 *   - Guard against duplicate connections via readyState check
 *   - Retry counter resets to 0 on each successful connection
 *   - Manual connect/disconnect controls
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import type { MetricPayload, PredictionResult, ActionEvent, ConnectionStatus } from '@/lib/types';
import { WS_URL, WS_MAX_RETRY_DELAY_MS } from '@/lib/constants';

// ── Hook Interface ────────────────────────────────────────────────────────────

interface UseWebSocketOptions {
  onMetric?:     (data: MetricPayload)    => void;
  onPrediction?: (data: PredictionResult) => void;
  onAction?:     (data: ActionEvent)      => void;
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
  const wsRef      = useRef<WebSocket | null>(null);
  const retriesRef = useRef(0);
  const timerRef   = useRef<ReturnType<typeof setTimeout> | null>(null);
  const unmountRef = useRef(false);

  /**
   * Callback refs: store latest callbacks without causing WebSocket to reconnect.
   * If we used the callbacks directly in the dependency array of useEffect,
   * every time the parent component re-renders with a new inline function
   * the WebSocket would disconnect and reconnect — not acceptable at 33 msgs/s.
   */
  const callbacksRef = useRef({
    onMetric:     options.onMetric,
    onPrediction: options.onPrediction,
    onAction:     options.onAction,
  });

  // Keep callbacks ref current on every render
  useEffect(() => {
    callbacksRef.current = {
      onMetric:     options.onMetric,
      onPrediction: options.onPrediction,
      onAction:     options.onAction,
    };
  });

  // ── Reconnection delay formula ───────────────────────────────────────────
  const getRetryDelay = (attempt: number): number =>
    Math.min(1000 * Math.pow(2, attempt), WS_MAX_RETRY_DELAY_MS);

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
    };

    ws.onmessage = (event: MessageEvent) => {
      if (unmountRef.current) return;

      setMessageCount(c => c + 1);

      try {
        const message = JSON.parse(event.data as string) as {
          type: string;
          data: MetricPayload | PredictionResult | ActionEvent;
        };

        // Route by message type — ONLY data ingestion path in the entire app
        switch (message.type) {
          case 'metric':
            callbacksRef.current.onMetric?.(message.data as MetricPayload);
            break;
          case 'prediction':
            callbacksRef.current.onPrediction?.(message.data as PredictionResult);
            break;
          case 'action':
            callbacksRef.current.onAction?.(message.data as ActionEvent);
            break;
          default:
            console.warn('[WebSocket] Unknown message type:', message.type);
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
  }, [autoReconnect, maxRetries]); // Stable: options that change reconnect behavior

  // ── Manual disconnect ────────────────────────────────────────────────────
  const disconnect = useCallback(() => {
    // Cancel any pending reconnect timer
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    if (wsRef.current) {
      wsRef.current.close(1000, 'Manual disconnect');
      wsRef.current = null;
    }
    setStatus('disconnected');
    retriesRef.current = 0;
  }, []);

  // ── Lifecycle ────────────────────────────────────────────────────────────
  useEffect(() => {
    unmountRef.current = false;
    connect();

    return () => {
      // Clean up on unmount — prevent state updates after component is gone
      unmountRef.current = true;
      if (timerRef.current) clearTimeout(timerRef.current);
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
