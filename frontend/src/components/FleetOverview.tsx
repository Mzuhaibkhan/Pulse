'use client';

/**
 * Pulse Dashboard — Fleet Overview Grid
 * Polite Chaos Aesthetic: Editorial card structure, bold index numbering,
 * high-contrast segmented telemetry bars, and tactile hover feedback.
 */

import { useCallback, memo }  from 'react';
import { useFleetStore }      from '@/stores/fleetStore';
import StatusBadge            from './StatusBadge';
import EmptyState             from './EmptyState';
import {
  ENV_COLORS,
  STATE_COLORS,
}                             from '@/lib/constants';
import { HealthState }        from '@/lib/types';
import { formatTimeAgo, formatPercent, formatMB } from '@/lib/utils';
import { Server, Layers }     from 'lucide-react';
import type { ContainerState } from '@/lib/types';

interface FleetOverviewProps {
  onPipelineClick?: (pipelineId: string) => void;
}

export default function FleetOverview({ onPipelineClick }: FleetOverviewProps) {
  const pipelineIds = useFleetStore(
    useCallback(
      (s) => Array.from(s.pipelines.keys()),
      []
    )
  );

  if (pipelineIds.length === 0) {
    return (
      <EmptyState
        icon={<Server size={36} />}
        title="No pipelines registered yet"
        description="Connect a Pulse agent to begin streaming real-time telemetry into the fleet radar."
      />
    );
  }

  return (
    <div
      style={{
        display:             'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(300px, 1fr))',
        gap:                 '1.25rem',
      }}
    >
      {pipelineIds.map((pipelineId, index) => (
        <PipelineCard
          key={pipelineId}
          pipelineId={pipelineId}
          index={String(index + 1).padStart(2, '0')}
          onClick={() => onPipelineClick?.(pipelineId)}
        />
      ))}
    </div>
  );
}

// ── Pipeline Card (Polite Chaos Editorial Structure) ─────────────────────────

interface PipelineCardProps {
  pipelineId: string;
  index:      string;
  onClick:    () => void;
}

const PipelineCard = memo(
  function PipelineCard({ pipelineId, index, onClick }: PipelineCardProps) {
    const pipeline = useFleetStore(
      useCallback(
        (s) => s.pipelines.get(pipelineId),
        [pipelineId]
      )
    );

    if (!pipeline) return null;

    const {
      config,
      aggregate_health,
      container_count,
      healthy_count,
      transient_count,
      danger_count,
      containers,
    } = pipeline;

    let worstContainer: ContainerState | null = null;
    for (const c of containers.values()) {
      if (!worstContainer || c.health > worstContainer.health) {
        worstContainer = c;
      }
    }

    let latestUpdated: string | null = null;
    for (const c of containers.values()) {
      if (c.last_updated && (!latestUpdated || c.last_updated > latestUpdated)) {
        latestUpdated = c.last_updated;
      }
    }

    const envClass = ENV_COLORS[config.environment] ?? ENV_COLORS['development'];

    const total       = container_count || 1;
    const healthyPct  = (healthy_count   / total) * 100;
    const transientPct= (transient_count / total) * 100;
    const dangerPct   = (danger_count    / total) * 100;

    const isDanger = aggregate_health === HealthState.IMPENDING_CRASH;

    return (
      <div
        className="pipeline-card"
        onClick={onClick}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => e.key === 'Enter' && onClick()}
        style={{
          contentVisibility:    'auto',
          containIntrinsicSize: '0 220px',
          backgroundColor:      'var(--pulse-surface)',
          border: isDanger
            ? '1px solid rgba(255, 110, 20, 0.65)'
            : '1px solid var(--pulse-border)',
          borderRadius:         '12px',
          padding:              '1.25rem',
          boxShadow: isDanger
            ? '0 0 20px rgba(255, 110, 20, 0.25)'
            : '0 4px 16px rgba(0, 0, 0, 0.25)',
          animation: isDanger ? 'pulseGlow 2.5s ease-in-out infinite' : undefined,
        }}
      >
        {/* ── Top Row: Index + Title + Environment Badge ── */}
        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: '0.75rem' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '2px' }}>
              <span
                style={{
                  fontFamily:    '"Geist Mono", monospace',
                  fontSize:      '11px',
                  fontWeight:    700,
                  color:         'var(--base-500)',
                  letterSpacing: '0.05em',
                }}
              >
                [{index}]
              </span>
              <h3
                style={{
                  fontFamily:    '"Big Shoulders Display", sans-serif',
                  fontSize:      '1.35rem',
                  fontWeight:    900,
                  color:         'var(--base-100)',
                  letterSpacing: '-0.02em',
                  textTransform: 'uppercase',
                  margin:        0,
                  lineHeight:    1,
                }}
              >
                {config.display_name}
              </h3>
            </div>

            <div
              style={{
                display:       'flex',
                alignItems:    'center',
                gap:           '5px',
                fontFamily:    '"Geist Mono", monospace',
                fontSize:      '11px',
                color:         'var(--base-300)',
                letterSpacing: '0.04em',
              }}
            >
              <Layers size={11} />
              <span>{container_count} CONTAINER{container_count !== 1 ? 'S' : ''}</span>
            </div>
          </div>

          <span
            className="env-tag"
            style={{ ...parseEnvStyle(envClass) }}
          >
            {config.environment}
          </span>
        </div>

        {/* ── Segmented Minimal Health Bar ── */}
        <div
          style={{
            height:          '4px',
            borderRadius:    '2px',
            overflow:        'hidden',
            display:         'flex',
            marginBottom:    '1rem',
            backgroundColor: 'rgba(255, 255, 255, 0.05)',
          }}
        >
          {healthyPct > 0 && (
            <div style={{ width: `${healthyPct}%`, backgroundColor: STATE_COLORS[HealthState.HEALTHY], transition: 'width 0.4s ease' }} />
          )}
          {transientPct > 0 && (
            <div style={{ width: `${transientPct}%`, backgroundColor: STATE_COLORS[HealthState.TRANSIENT_SPIKE], transition: 'width 0.4s ease' }} />
          )}
          {dangerPct > 0 && (
            <div style={{ width: `${dangerPct}%`, backgroundColor: STATE_COLORS[HealthState.IMPENDING_CRASH], transition: 'width 0.4s ease' }} />
          )}
        </div>

        {/* ── Metric Telemetry Snapshot ── */}
        {worstContainer?.last_metric && (
          <div
            style={{
              display:      'grid',
              gridTemplateColumns: '1fr 1fr',
              gap:          '0.5rem',
              marginBottom: '1rem',
            }}
          >
            <MetricChip
              label="CPU"
              value={formatPercent(worstContainer.last_metric.cpu_usage_pct)}
              color={worstContainer.last_metric.cpu_usage_pct > 85 ? 'var(--base-500)' : 'var(--base-100)'}
            />
            <MetricChip
              label="MEM"
              value={formatMB(worstContainer.last_metric.memory_usage_mb)}
              color="var(--base-200)"
            />
          </div>
        )}

        {/* ── Footer: Status Badge & Sync Timestamp ── */}
        <div
          style={{
            display:        'flex',
            alignItems:     'center',
            justifyContent: 'space-between',
            paddingTop:     '0.5rem',
            borderTop:      '1px solid rgba(227, 227, 219, 0.06)',
          }}
        >
          <StatusBadge health={aggregate_health} size="sm" />
          {latestUpdated && (
            <span
              style={{
                fontSize:      '10px',
                color:         'var(--base-300)',
                fontFamily:    '"Geist Mono", monospace',
                letterSpacing: '0.04em',
              }}
            >
              {formatTimeAgo(latestUpdated)}
            </span>
          )}
        </div>
      </div>
    );
  },
  (prev, next) => prev.pipelineId === next.pipelineId && prev.onClick === next.onClick
);

// ── Sub-component: Tactile Metric Chip ────────────────────────────────────────

const MetricChip = memo(function MetricChip(
  { label, value, color }: { label: string; value: string; color: string }
) {
  return (
    <div
      style={{
        backgroundColor: 'rgba(227, 227, 219, 0.03)',
        border:          '1px solid rgba(227, 227, 219, 0.06)',
        borderRadius:    '6px',
        padding:         '6px 10px',
      }}
    >
      <div
        style={{
          fontSize:      '9px',
          color:         'var(--base-300)',
          fontFamily:    '"Geist Mono", monospace',
          textTransform: 'uppercase',
          letterSpacing: '0.1em',
          marginBottom:  '2px',
        }}
      >
        {label}
      </div>
      <div
        style={{
          fontSize:      '14px',
          fontWeight:    700,
          color,
          fontFamily:    '"Geist Mono", monospace',
          letterSpacing: '-0.02em',
        }}
      >
        {value}
      </div>
    </div>
  );
});

function parseEnvStyle(envClass: string): React.CSSProperties {
  if (envClass.includes('ff6e14') || envClass.includes('danger')) {
    return {
      backgroundColor: 'rgba(255, 110, 20, 0.12)',
      color:           'var(--base-500)',
      border:          '1px solid rgba(255, 110, 20, 0.35)',
    };
  }
  if (envClass.includes('amber') || envClass.includes('transient')) {
    return {
      backgroundColor: 'rgba(251, 191, 36, 0.12)',
      color:           'var(--pulse-transient)',
      border:          '1px solid rgba(251, 191, 36, 0.35)',
    };
  }
  return {
    backgroundColor: 'rgba(47, 114, 169, 0.15)',
    color:           '#60a5fa',
    border:          '1px solid rgba(47, 114, 169, 0.35)',
  };
}
