'use client';

// ══════════════════════════════════════════════════════════════
// ConnectionIndicator — WebSocket status widget for the header
// ══════════════════════════════════════════════════════════════

import { ConnectionStatus } from '@/lib/types';

interface ConnectionIndicatorProps {
  status: ConnectionStatus;
  messageCount: number;
}

const STATUS_CONFIG: Record<ConnectionStatus, { dotClass: string; label: string }> = {
  connected:    { dotClass: 'status-dot status-dot-healthy',  label: 'Live'         },
  connecting:   { dotClass: 'status-dot status-dot-transient', label: 'Connecting…' },
  disconnected: { dotClass: 'status-dot status-dot-danger',   label: 'Offline'      },
  error:        { dotClass: 'status-dot status-dot-danger',   label: 'Error'        },
};

export default function ConnectionIndicator({ status, messageCount }: ConnectionIndicatorProps) {
  const config = STATUS_CONFIG[status];

  return (
    <div
      id="connection-indicator"
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: '0.5rem',
        padding: '0.25rem 0.75rem',
        borderRadius: '9999px',
        backgroundColor: 'rgba(255,255,255,0.05)',
        border: '1px solid rgba(255,255,255,0.08)',
      }}
    >
      <span className={config.dotClass} />
      <span
        style={{
          fontSize: '0.75rem',
          fontWeight: 500,
          color: 'var(--pulse-subtext)',
        }}
      >
        {config.label}
      </span>
      {status === 'connected' && messageCount > 0 && (
        <span
          style={{
            fontSize: '0.7rem',
            color: 'var(--pulse-muted)',
            fontFamily: 'var(--font-mono)',
          }}
        >
          {messageCount.toLocaleString()} msgs
        </span>
      )}
    </div>
  );
}
