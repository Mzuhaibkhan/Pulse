'use client';

// ══════════════════════════════════════════════════════════════
// Pulse Dashboard — WebSocket Connection Hook
//
// Manages the persistent WebSocket connection to the Pulse backend.
// This is the ONLY data ingestion point — all telemetry, predictions,
// and action events arrive through this single channel.
//
// Features:
// - Auto-reconnect with exponential backoff (1s → 2s → 4s → ... → 30s max)
// - Message type routing (metric, prediction, action)
// - Connection state tracking for UI indicators
// - Callback ref pattern to prevent unnecessary reconnects
// - Graceful cleanup on unmount
//
// Architecture: All data is PUSHED from server to client.
// Zero polling. Zero page refresh.
// ══════════════════════════════════════════════════════════════

import { useEffect, useRef, useCallback, useState } from 'react';
import { WSMessage, MetricPayload, PredictionResult, ActionEvent, ConnectionStatus } from '@/lib/types';
import { WS_URL } from '@/lib/constants';

interface UseWebSocketOptions {
  /** Called for every incoming "metric" message */
  onMetric?: (data: MetricPayload) => void;
  /** Called for every incoming "prediction" message */
  onPrediction?: (data: PredictionResult) => void;
  /** Called for every incoming "action" message */
  onAction?: (data: ActionEvent) => void;
  /** Auto-reconnect on disconnect (default: true) */
  autoReconnect?: boolean;
  /** Maximum reconnect attempts (default: unlimited) */
  maxRetries?: number;
}

interface UseWebSocketReturn {
  /** Current connection status */
  status: ConnectionStatus;
  /** Total messages received since connection established */
  messageCount: number;
  /** Convenience boolean — true when status === 'connected' */
  isConnected: boolean;
  /** Manually trigger a connection (normally called automatically on mount) */
  connect: () => void;
  /** Manually disconnect (disables auto-reconnect) */
  disconnect: () => void;
}

/**
 * Custom hook for managing the Pulse backend WebSocket connection.
 *
 * @example
 * ```tsx
 * const { status, messageCount, isConnected } = useWebSocket({
 *   onMetric: (data) => store.handleMetric(data),
 *   onPrediction: (data) => store.handlePrediction(data),
 *   onAction: (data) => store.handleAction(data),
 * });
 * ```
 */
export function useWebSocket(options: UseWebSocketOptions = {}): UseWebSocketReturn {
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
  const manualDisconnectRef = useRef(false);

  // Store callbacks in refs to avoid reconnection on callback reference changes.
  // This is critical — without this, any parent re-render would cause reconnect.
  const callbacksRef = useRef({ onMetric, onPrediction, onAction });
  useEffect(() => {
    callbacksRef.current = { onMetric, onPrediction, onAction };
  });

  const connect = useCallback(() => {
    // Guard against duplicate connections
    if (
      wsRef.current?.readyState === WebSocket.OPEN ||
      wsRef.current?.readyState === WebSocket.CONNECTING
    ) {
      return;
    }

    manualDisconnectRef.current = false;
    setStatus('connecting');
    console.log(`[WebSocket] Connecting to ${WS_URL}...`);

    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => {
      console.log('[WebSocket] Connected ✅');
      setStatus('connected');
      retriesRef.current = 0; // Reset backoff counter on successful connect
    };

    ws.onmessage = (event: MessageEvent) => {
      try {
        const message = JSON.parse(event.data) as WSMessage;
        setMessageCount((prev) => prev + 1);

        // Route message to appropriate handler based on type field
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
            console.warn('[WebSocket] Unknown message type:', (message as WSMessage).type);
        }
      } catch (err) {
        console.error('[WebSocket] Failed to parse message:', err, event.data);
      }
    };

    ws.onerror = (err) => {
      console.error('[WebSocket] Error:', err);
      setStatus('error');
    };

    ws.onclose = (event: CloseEvent) => {
      console.log(`[WebSocket] Disconnected (code=${event.code}, reason=${event.reason})`);
      setStatus('disconnected');
      wsRef.current = null;

      // Skip reconnect if user manually disconnected
      if (manualDisconnectRef.current) return;

      // Auto-reconnect with exponential backoff
      if (autoReconnect && retriesRef.current < maxRetries) {
        // Exponential backoff: min(1s × 2^attempt, 30s)
        const delay = Math.min(1000 * Math.pow(2, retriesRef.current), 30_000);
        console.log(
          `[WebSocket] Reconnecting in ${delay / 1000}s... ` +
          `(attempt ${retriesRef.current + 1})`
        );
        retriesRef.current += 1;
        retryTimeoutRef.current = setTimeout(connect, delay);
      }
    };
  }, [autoReconnect, maxRetries]); // eslint-disable-line react-hooks/exhaustive-deps

  const disconnect = useCallback(() => {
    manualDisconnectRef.current = true;
    if (retryTimeoutRef.current) {
      clearTimeout(retryTimeoutRef.current);
      retryTimeoutRef.current = null;
    }
    if (wsRef.current) {
      wsRef.current.close(1000, 'Client disconnected');
      wsRef.current = null;
    }
    setStatus('disconnected');
  }, []);

  // Auto-connect on mount, cleanup on unmount
  useEffect(() => {
    connect();
    return () => {
      manualDisconnectRef.current = true;
      if (retryTimeoutRef.current) clearTimeout(retryTimeoutRef.current);
      if (wsRef.current) wsRef.current.close(1000, 'Component unmounted');
    };
  }, [connect]);

  return {
    status,
    messageCount,
    isConnected: status === 'connected',
    connect,
    disconnect,
  };
}
