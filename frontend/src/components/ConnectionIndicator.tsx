'use client';

/**
 * Pulse Dashboard — WebSocket Connection Status Indicator
 *
 * Displays a colored dot + label reflecting the current WebSocket state.
 *
 * 4 states:
 *   connected     → green dot,  "Live" + message count
 *   connecting    → amber dot,  "Connecting..." (blinking animation)
 *   disconnected  → red dot,    "Offline"
 *   error         → red dot,    "Error" (pulsing animation)
 */

import type { ConnectionStatus } from '@/lib/types';

interface ConnectionIndicatorProps {
  status:       ConnectionStatus;
  messageCount: number;
}

interface StateConfig {
  dotClass:  string;
  label:     string;
  textColor: string;
}

const STATE_CONFIG: Record<ConnectionStatus, StateConfig> = {
  connected: {
    dotClass:  'status-dot status-dot-healthy',
    label:     'Live',
    textColor: 'var(--pulse-healthy)',
  },
  connecting: {
    dotClass:  'status-dot status-dot-transient',
    label:     'Connecting...',
    textColor: 'var(--pulse-transient)',
  },
  disconnected: {
    dotClass:  'status-dot',
    label:     'Offline',
    textColor: 'var(--pulse-muted)',
  },
  error: {
    dotClass:  'status-dot status-dot-danger',
    label:     'Error',
    textColor: 'var(--pulse-danger)',
  },
};

export default function ConnectionIndicator({
  status,
  messageCount,
}: ConnectionIndicatorProps) {
  const config = STATE_CONFIG[status];

  return (
    <div
      style={{
        display:         'flex',
        alignItems:      'center',
        gap:             '6px',
        padding:         '4px 10px',
        borderRadius:    '999px',
        backgroundColor: 'rgba(255, 255, 255, 0.04)',
        border:          '1px solid rgba(255, 255, 255, 0.06)',
      }}
    >
      {/* Status dot with state-specific glow/animation */}
      <span
        className={config.dotClass}
        style={
          status === 'disconnected'
            ? { backgroundColor: 'var(--pulse-muted)', boxShadow: 'none' }
            : undefined
        }
      />

      {/* Label */}
      <span
        style={{
          fontSize:   '12px',
          fontWeight: 600,
          color:      config.textColor,
          whiteSpace: 'nowrap',
        }}
      >
        {config.label}
      </span>

      {/* Message count — only shown when connected */}
      {status === 'connected' && (
        <span
          style={{
            fontSize:    '11px',
            color:       'var(--pulse-muted)',
            fontFamily:  'var(--font-mono)',
            borderLeft:  '1px solid rgba(255,255,255,0.1)',
            paddingLeft: '6px',
            marginLeft:  '2px',
          }}
        >
          {messageCount.toLocaleString()} msgs
        </span>
      )}
    </div>
  );
}
