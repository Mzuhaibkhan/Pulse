'use client';

/**
 * Pulse Dashboard — Top Header Bar
 *
 * Sticky 56px header with three sections:
 *   Left   — "Pulse" wordmark + version badge
 *   Center — Fleet health summary pills (🟢 N Healthy, 🟡 N Transient, 🔴 N At-Risk)
 *   Right  — <ConnectionIndicator> + last-updated timestamp
 *
 * Data sources:
 *   useFleetStore().getFleetHealth() — live container counts per state
 *   useFleetStore().lastUpdated      — ISO timestamp of most recent metric
 */

import { useFleetStore }        from '@/stores/fleetStore';
import { STATE_ICONS }          from '@/lib/constants';
import { HealthState }          from '@/lib/types';
import { formatTimeAgo }        from '@/lib/utils';
import ConnectionIndicator       from './ConnectionIndicator';
import type { ConnectionStatus } from '@/lib/types';

interface HeaderProps {
  wsStatus:      ConnectionStatus;
  messageCount:  number;
}

export default function Header({ wsStatus, messageCount }: HeaderProps) {
  const getFleetHealth = useFleetStore((s) => s.getFleetHealth);
  const lastUpdated    = useFleetStore((s) => s.lastUpdated);

  const health = getFleetHealth();

  return (
    <header
      style={{
        position:        'sticky',
        top:             0,
        zIndex:          40,
        height:          '56px',
        display:         'flex',
        alignItems:      'center',
        justifyContent:  'space-between',
        padding:         '0 1.5rem',
        backgroundColor: 'color-mix(in srgb, var(--pulse-base) 85%, transparent)',
        backdropFilter:  'blur(16px)',
        WebkitBackdropFilter: 'blur(16px)',
        borderBottom:    '1px solid rgba(255, 255, 255, 0.05)',
      }}
    >
      {/* ── Left: Wordmark ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem' }}>
        <span
          style={{
            fontSize:   '1.1rem',
            fontWeight: 700,
            color:      'var(--pulse-text)',
            letterSpacing: '-0.02em',
          }}
        >
          Pulse
        </span>
        <span
          style={{
            fontSize:        '10px',
            fontWeight:      600,
            color:           'var(--pulse-primary)',
            backgroundColor: 'rgba(233, 69, 96, 0.12)',
            border:          '1px solid rgba(233, 69, 96, 0.25)',
            borderRadius:    '4px',
            padding:         '1px 6px',
            letterSpacing:   '0.05em',
            fontFamily:      'var(--font-mono)',
          }}
        >
          v1.0
        </span>
      </div>

      {/* ── Center: Fleet Health Pills ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
        <HealthPill
          icon={STATE_ICONS[HealthState.HEALTHY]}
          count={health.healthy}
          label="Healthy"
          color="var(--pulse-healthy)"
          bgColor="rgba(166, 227, 161, 0.1)"
          borderColor="rgba(166, 227, 161, 0.2)"
        />
        <HealthPill
          icon={STATE_ICONS[HealthState.TRANSIENT_SPIKE]}
          count={health.transient}
          label="Transient"
          color="var(--pulse-transient)"
          bgColor="rgba(249, 226, 175, 0.1)"
          borderColor="rgba(249, 226, 175, 0.2)"
        />
        <HealthPill
          icon={STATE_ICONS[HealthState.IMPENDING_CRASH]}
          count={health.danger}
          label="At-Risk"
          color="var(--pulse-danger)"
          bgColor="rgba(233, 69, 96, 0.1)"
          borderColor="rgba(233, 69, 96, 0.2)"
        />
      </div>

      {/* ── Right: Connection + Timestamp ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
        {lastUpdated && (
          <span
            style={{
              fontSize: '11px',
              color:    'var(--pulse-muted)',
              fontFamily: 'var(--font-mono)',
            }}
          >
            {formatTimeAgo(lastUpdated)}
          </span>
        )}
        <ConnectionIndicator status={wsStatus} messageCount={messageCount} />
      </div>
    </header>
  );
}

// ── Sub-component: Fleet health pill ─────────────────────────────────────────

interface HealthPillProps {
  icon:        string;
  count:       number;
  label:       string;
  color:       string;
  bgColor:     string;
  borderColor: string;
}

function HealthPill({ icon, count, label, color, bgColor, borderColor }: HealthPillProps) {
  return (
    <div
      style={{
        display:         'flex',
        alignItems:      'center',
        gap:             '5px',
        padding:         '3px 10px',
        borderRadius:    '999px',
        backgroundColor: bgColor,
        border:          `1px solid ${borderColor}`,
        fontSize:        '12px',
        fontWeight:      600,
        color,
        whiteSpace:      'nowrap',
      }}
    >
      <span style={{ fontSize: '10px' }}>{icon}</span>
      <span style={{ fontFamily: 'var(--font-mono)' }}>{count}</span>
      <span style={{ fontWeight: 400, color: 'var(--pulse-subtext)' }}>{label}</span>
    </div>
  );
}
