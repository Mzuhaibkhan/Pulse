'use client';

/**
 * Pulse Dashboard — Architectural Header Bar
 * Polite Chaos Aesthetic: Monochromatic soot background, uppercase Big Shoulders Display wordmark,
 * high-contrast health capsules, and live telemetry ticker.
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
        height:          '64px',
        display:         'flex',
        alignItems:      'center',
        justifyContent:  'space-between',
        padding:         '0 2rem',
        backgroundColor: 'var(--pulse-surface)',
        borderBottom:    '1px solid var(--pulse-border)',
        boxShadow:       '0 4px 20px rgba(0, 0, 0, 0.4)',
      }}
    >
      {/* ── Left: Wordmark & Classification ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: '0.5rem' }}>
          <span
            style={{
              fontFamily:    '"Big Shoulders Display", sans-serif',
              fontSize:      '2rem',
              fontWeight:    900,
              color:         'var(--base-100)',
              letterSpacing: '-0.03em',
              textTransform: 'uppercase',
              lineHeight:    1,
            }}
          >
            PULSE
          </span>
          <span
            style={{
              fontFamily:    '"Geist Mono", monospace',
              fontSize:      '10px',
              fontWeight:    600,
              color:         'var(--base-500)',
              backgroundColor: 'rgba(255, 110, 20, 0.12)',
              border:        '1px solid rgba(255, 110, 20, 0.35)',
              borderRadius:  '4px',
              padding:       '2px 6px',
              letterSpacing: '0.08em',
            }}
          >
            DEPT // 101
          </span>
        </div>

        <span
          style={{
            fontFamily:    '"Geist Mono", monospace',
            fontSize:      '11px',
            color:         'var(--base-300)',
            letterSpacing: '0.05em',
            display:       'none',
          }}
          className="header-tagline"
        >
          [ AUTONOMOUS REMEDIATION ]
        </span>
      </div>

      {/* ── Center: Fleet Health Capsules ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
        <HealthPill
          icon="●"
          count={health.healthy}
          label="OPTIMAL"
          color="var(--pulse-healthy)"
          bgColor="rgba(52, 211, 153, 0.08)"
          borderColor="rgba(52, 211, 153, 0.25)"
        />
        <HealthPill
          icon="▲"
          count={health.transient}
          label="TRANSIENT"
          color="var(--pulse-transient)"
          bgColor="rgba(251, 191, 36, 0.08)"
          borderColor="rgba(251, 191, 36, 0.25)"
        />
        <HealthPill
          icon="✕"
          count={health.danger}
          label="AT-RISK"
          color="var(--pulse-danger)"
          bgColor="rgba(255, 110, 20, 0.12)"
          borderColor="rgba(255, 110, 20, 0.4)"
          isAlert={health.danger > 0}
        />
      </div>

      {/* ── Right: Connection + Last Synced ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '1.25rem' }}>
        {lastUpdated && (
          <div
            style={{
              display:       'flex',
              alignItems:    'center',
              gap:           '6px',
              fontFamily:    '"Geist Mono", monospace',
              fontSize:      '11px',
              color:         'var(--base-300)',
              letterSpacing: '0.04em',
            }}
          >
            <span style={{ color: 'var(--base-300)' }}>SYNC:</span>
            <span style={{ color: 'var(--base-100)' }}>{formatTimeAgo(lastUpdated)}</span>
          </div>
        )}
        <ConnectionIndicator status={wsStatus} messageCount={messageCount} />
      </div>

      <style>{`
        @media (min-width: 1024px) {
          .header-tagline { display: inline-block !important; }
        }
      `}</style>
    </header>
  );
}

// ── Sub-component: Health Pill ───────────────────────────────────────────────

interface HealthPillProps {
  icon:        string;
  count:       number;
  label:       string;
  color:       string;
  bgColor:     string;
  borderColor: string;
  isAlert?:    boolean;
}

function HealthPill({
  icon,
  count,
  label,
  color,
  bgColor,
  borderColor,
  isAlert,
}: HealthPillProps) {
  return (
    <div
      style={{
        display:         'flex',
        alignItems:      'center',
        gap:             '7px',
        padding:         '4px 12px',
        borderRadius:    '999px',
        backgroundColor: bgColor,
        border:          `1px solid ${borderColor}`,
        animation:       isAlert ? 'pulseGlow 2s ease-in-out infinite' : undefined,
      }}
    >
      <span style={{ fontSize: '9px', color }}>{icon}</span>
      <span
        style={{
          fontFamily:    '"Geist Mono", monospace',
          fontSize:      '13px',
          fontWeight:    700,
          color,
          lineHeight:    1,
        }}
      >
        {count}
      </span>
      <span
        style={{
          fontFamily:    '"PP Pangram Sans", sans-serif',
          fontSize:      '10px',
          fontWeight:    800,
          letterSpacing: '0.06em',
          color:         'var(--base-200)',
          textTransform: 'uppercase',
          lineHeight:    1,
        }}
      >
        {label}
      </span>
    </div>
  );
}
