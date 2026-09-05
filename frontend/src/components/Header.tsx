'use client';

// ══════════════════════════════════════════════════════════════
// Header — Top navigation bar with fleet health summary
// ══════════════════════════════════════════════════════════════

import { useFleetStore } from '@/stores/fleetStore';
import { formatTimeAgo } from '@/lib/utils';
import ConnectionIndicator from './ConnectionIndicator';
import { ConnectionStatus } from '@/lib/types';
import { Activity } from 'lucide-react';

interface HeaderProps {
  wsStatus: ConnectionStatus;
  messageCount: number;
}

export default function Header({ wsStatus, messageCount }: HeaderProps) {
  const lastUpdated = useFleetStore((state) => state.lastUpdated);
  const { total, healthy, transient, danger } = useFleetStore((state) =>
    state.getFleetHealth()
  );

  return (
    <header
      id="header"
      style={{
        position: 'sticky',
        top: 0,
        zIndex: 40,
        height: '3.5rem',          /* 56px */
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        paddingLeft: '1.5rem',
        paddingRight: '1.5rem',
        background: 'color-mix(in srgb, var(--pulse-base) 85%, transparent)',
        backdropFilter: 'blur(16px)',
        WebkitBackdropFilter: 'blur(16px)',
        borderBottom: '1px solid rgba(255,255,255,0.05)',
      }}
    >
      {/* ── Left: Logo + Title ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
        <Activity size={18} color="var(--pulse-primary)" strokeWidth={2} />
        <span
          style={{
            fontWeight: 700,
            fontSize: '1rem',
            color: 'var(--pulse-text)',
            letterSpacing: '-0.01em',
          }}
        >
          Pulse
        </span>
        <span
          style={{
            fontSize: '0.65rem',
            fontWeight: 600,
            padding: '0.1rem 0.4rem',
            borderRadius: '0.25rem',
            backgroundColor: 'rgba(233,69,96,0.15)',
            color: 'var(--pulse-primary)',
            border: '1px solid rgba(233,69,96,0.3)',
            letterSpacing: '0.05em',
          }}
        >
          v1.0
        </span>
      </div>

      {/* ── Center: Fleet Health Pills ── */}
      {total > 0 && (
        <div
          id="fleet-health-summary"
          style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}
        >
          <HealthPill count={healthy} label="Healthy" color="var(--pulse-healthy)" />
          <HealthPill count={transient} label="Transient" color="var(--pulse-transient)" />
          <HealthPill count={danger} label="At-Risk" color="var(--pulse-danger)" />
        </div>
      )}

      {/* ── Right: Connection Status + Timestamp ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
        {lastUpdated && (
          <span style={{ fontSize: '0.7rem', color: 'var(--pulse-muted)' }}>
            {formatTimeAgo(lastUpdated)}
          </span>
        )}
        <ConnectionIndicator status={wsStatus} messageCount={messageCount} />
      </div>
    </header>
  );
}

// ── Sub-component: Health count pill ──

interface HealthPillProps {
  count: number;
  label: string;
  color: string;
}

function HealthPill({ count, label, color }: HealthPillProps) {
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: '0.375rem',
        padding: '0.2rem 0.6rem',
        borderRadius: '9999px',
        backgroundColor: `color-mix(in srgb, ${color} 10%, transparent)`,
        border: `1px solid color-mix(in srgb, ${color} 25%, transparent)`,
      }}
    >
      <span
        className="status-dot"
        style={{ backgroundColor: color, width: '0.5rem', height: '0.5rem' }}
      />
      <span style={{ fontSize: '0.75rem', fontWeight: 600, color }}>
        {count}
      </span>
      <span style={{ fontSize: '0.7rem', color: 'var(--pulse-muted)' }}>
        {label}
      </span>
    </div>
  );
}
