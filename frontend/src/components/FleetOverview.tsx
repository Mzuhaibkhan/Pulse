'use client';

/**
 * Pulse Dashboard — Fleet Overview Grid
 *
 * Responsive card grid showing all registered pipelines at a glance.
 * Each card displays: name, environment tag, container count, health bar,
 * aggregate health dot, worst container state, and last-updated time.
 *
 * Data source: useFleetStore().pipelines (Map<pipeline_id, PipelineState>)
 * Renders an EmptyState when no pipelines are registered.
 */

import { useFleetStore }  from '@/stores/fleetStore';
import StatusBadge        from './StatusBadge';
import EmptyState         from './EmptyState';
import {
  ENV_COLORS,
  STATE_COLORS,
  STATE_LABELS,
}                         from '@/lib/constants';
import { HealthState }    from '@/lib/types';
import { formatTimeAgo, formatPercent, formatMB } from '@/lib/utils';
import { Server, Container } from 'lucide-react';

interface FleetOverviewProps {
  onPipelineClick?: (pipelineId: string) => void;
}

export default function FleetOverview({ onPipelineClick }: FleetOverviewProps) {
  const pipelines = useFleetStore((s) => s.pipelines);

  if (pipelines.size === 0) {
    return (
      <EmptyState
        icon={<Server size={36} />}
        title="No pipelines registered yet"
        description="Connect a Pulse agent to a pipeline to start seeing real-time container health data here."
      />
    );
  }

  return (
    <div
      style={{
        display:             'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
        gap:                 '1rem',
      }}
    >
      {Array.from(pipelines.values()).map((pipeline) => (
        <PipelineCard
          key={pipeline.config.pipeline_id}
          pipeline={pipeline}
          onClick={() => onPipelineClick?.(pipeline.config.pipeline_id)}
        />
      ))}
    </div>
  );
}

// ── Pipeline Card ─────────────────────────────────────────────────────────────

import type { PipelineState, ContainerState } from '@/lib/types';

interface PipelineCardProps {
  pipeline: PipelineState;
  onClick:  () => void;
}

function PipelineCard({ pipeline, onClick }: PipelineCardProps) {
  const { config, aggregate_health, container_count,
          healthy_count, transient_count, danger_count, containers } = pipeline;

  // Find the worst container (highest health state value)
  let worstContainer: ContainerState | null = null;
  for (const c of containers.values()) {
    if (!worstContainer || c.health > worstContainer.health) {
      worstContainer = c;
    }
  }

  // Most recently updated container timestamp
  let latestUpdated: string | null = null;
  for (const c of containers.values()) {
    if (c.last_updated && (!latestUpdated || c.last_updated > latestUpdated)) {
      latestUpdated = c.last_updated;
    }
  }

  const envClass = ENV_COLORS[config.environment] ?? ENV_COLORS['development'];

  // Health bar segment widths
  const total = container_count || 1;
  const healthyPct  = (healthy_count  / total) * 100;
  const transientPct= (transient_count / total) * 100;
  const dangerPct   = (danger_count   / total) * 100;

  // Danger border glow for IMPENDING_CRASH pipelines
  const isDanger = aggregate_health === HealthState.IMPENDING_CRASH;

  return (
    <div
      className="pipeline-card"
      onClick={onClick}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => e.key === 'Enter' && onClick()}
      style={{
        border: isDanger
          ? '1px solid rgba(233, 69, 96, 0.4)'
          : '1px solid rgba(255, 255, 255, 0.05)',
        animation: isDanger ? 'pulseGlow 2s ease-in-out infinite' : undefined,
      }}
    >
      {/* ── Top row: name + env tag ── */}
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: '0.5rem' }}>
        <div>
          <h3
            style={{
              fontSize:   '1rem',
              fontWeight: 700,
              color:      'var(--pulse-text)',
              margin:     0,
              lineHeight: 1.2,
            }}
          >
            {config.display_name}
          </h3>
          {/* Container count */}
          <div
            style={{
              display:    'flex',
              alignItems: 'center',
              gap:        '4px',
              marginTop:  '4px',
              fontSize:   '12px',
              color:      'var(--pulse-subtext)',
            }}
          >
            <Container size={12} />
            <span>{container_count} container{container_count !== 1 ? 's' : ''}</span>
          </div>
        </div>

        {/* Environment tag */}
        <span
          className="env-tag"
          style={{ ...parseEnvStyle(envClass) }}
        >
          {config.environment}
        </span>
      </div>

      {/* ── Health bar ── */}
      <div
        style={{
          height:       '6px',
          borderRadius: '3px',
          overflow:     'hidden',
          display:      'flex',
          marginBottom: '0.875rem',
          backgroundColor: 'rgba(255,255,255,0.05)',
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

      {/* ── Metric snapshot row (first container) ── */}
      {worstContainer?.last_metric && (
        <div
          style={{
            display:   'flex',
            gap:       '0.75rem',
            marginBottom: '0.875rem',
          }}
        >
          <MetricChip
            label="CPU"
            value={formatPercent(worstContainer.last_metric.cpu_usage_pct)}
            color={worstContainer.last_metric.cpu_usage_pct > 85 ? 'var(--pulse-danger)' : 'var(--pulse-blue)'}
          />
          <MetricChip
            label="MEM"
            value={formatMB(worstContainer.last_metric.memory_usage_mb)}
            color="var(--pulse-lavender)"
          />
        </div>
      )}

      {/* ── Footer: aggregate health + last updated ── */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <StatusBadge health={aggregate_health} size="sm" />
        {latestUpdated && (
          <span style={{ fontSize: '11px', color: 'var(--pulse-muted)', fontFamily: 'var(--font-mono)' }}>
            {formatTimeAgo(latestUpdated)}
          </span>
        )}
      </div>
    </div>
  );
}

// ── Sub-components ────────────────────────────────────────────────────────────

function MetricChip({ label, value, color }: { label: string; value: string; color: string }) {
  return (
    <div
      style={{
        flex:            1,
        backgroundColor: 'rgba(255,255,255,0.03)',
        border:          '1px solid rgba(255,255,255,0.06)',
        borderRadius:    '8px',
        padding:         '6px 10px',
      }}
    >
      <div style={{ fontSize: '10px', color: 'var(--pulse-muted)', marginBottom: '2px', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
        {label}
      </div>
      <div style={{ fontSize: '14px', fontWeight: 700, color, fontFamily: 'var(--font-mono)' }}>
        {value}
      </div>
    </div>
  );
}

/**
 * Parse the ENV_COLORS string (space-separated Tailwind classes that map to
 * inline CSS variables we use) into an inline style object.
 * Since we're using CSS variables rather than Tailwind at runtime here,
 * we derive the style from the environment name directly.
 */
function parseEnvStyle(envClass: string): React.CSSProperties {
  if (envClass.includes('danger')) {
    return {
      backgroundColor: 'rgba(233, 69, 96, 0.15)',
      color:           'var(--pulse-danger)',
      border:          '1px solid rgba(233, 69, 96, 0.3)',
    };
  }
  if (envClass.includes('transient')) {
    return {
      backgroundColor: 'rgba(249, 226, 175, 0.15)',
      color:           'var(--pulse-transient)',
      border:          '1px solid rgba(249, 226, 175, 0.3)',
    };
  }
  return {
    backgroundColor: 'rgba(137, 180, 250, 0.15)',
    color:           'var(--pulse-blue)',
    border:          '1px solid rgba(137, 180, 250, 0.3)',
  };
}
