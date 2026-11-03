'use client';

/**
 * Pulse Dashboard — WebSocket Connection Status Indicator
 * Polite Chaos Aesthetic: Sleek mono capsule with glowing neon status pip.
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
    label:     'LIVE // SYNCED',
    textColor: 'var(--pulse-healthy)',
  },
  connecting: {
    dotClass:  'status-dot status-dot-transient',
    label:     'HANDSHAKE...',
    textColor: 'var(--pulse-transient)',
  },
  disconnected: {
    dotClass:  'status-dot',
    label:     'OFFLINE',
    textColor: 'var(--base-300)',
  },
  error: {
    dotClass:  'status-dot status-dot-danger',
    label:     'LINK FAULT',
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
        gap:             '8px',
        padding:         '4px 12px',
        borderRadius:    '999px',
        backgroundColor: 'var(--pulse-surface)',
        border:          '1px solid var(--pulse-border)',
      }}
    >
      {/* Status pip */}
      <span
        className={config.dotClass}
        style={
          status === 'disconnected'
            ? { backgroundColor: 'var(--base-300)', boxShadow: 'none' }
            : undefined
        }
      />

      {/* Label */}
      <span
        style={{
          fontFamily:    '"Geist Mono", monospace',
          fontSize:      '11px',
          fontWeight:    600,
          letterSpacing: '0.06em',
          color:         config.textColor,
          whiteSpace:    'nowrap',
        }}
      >
        {config.label}
      </span>

      {/* Message count */}
      {status === 'connected' && (
        <span
          style={{
            fontFamily:    '"Geist Mono", monospace',
            fontSize:      '11px',
            color:         'var(--base-300)',
            borderLeft:    '1px solid var(--pulse-border)',
            paddingLeft:   '8px',
            marginLeft:    '2px',
          }}
        >
          {messageCount.toLocaleString()} EVT
        </span>
      )}
    </div>
  );
}
