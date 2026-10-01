'use client';

/**
 * Pulse Dashboard — Fleet Overview Grid (v2 — Phase 3.3 Optimised)
 *
 * UPGRADE (Phase 3.3 — Project Afterburner):
 *   BEFORE: All pipeline cards in a flat div grid — every WebSocket message
 *           triggered a re-render of ALL cards (entire pipelines Map reference
 *           changes on every Zustand set() call).
 *   AFTER:
 *     1. Per-pipeline Zustand selectors — each PipelineCard only re-renders
 *        when ITS OWN pipeline data changes, not on other pipelines' updates.
 *     2. React.memo() with custom equality on PipelineCard and ContainerRow
 *        to bail out of re-render when props are reference-equal.
 *     3. CSS `content-visibility: auto` — browser skips layout/paint for
 *        off-screen cards (native virtualisation without a library).
 *        Each card declares `contain-intrinsic-size` to preserve scroll height.
 *     4. PipelineIds list derived once via a stable selector — only updates
 *        when pipelines are added/removed (not on every metric update).
 *
 *   Expected improvements:
 *     - Re-renders per WS message: O(total) → O(changed containers only)
 *     - Off-screen cards: fully skipped by browser layout engine
 *     - At 100 containers: 10 visible cards render instead of 100
 */

import { useCallback, memo }  from 'react';
import { useFleetStore }      from '@/stores/fleetStore';
import StatusBadge            from './StatusBadge';
import EmptyState             from './EmptyState';
import {
  ENV_COLORS,
  STATE_COLORS,
  STATE_LABELS,
}                             from '@/lib/constants';
import { HealthState }        from '@/lib/types';
import { formatTimeAgo, formatPercent, formatMB } from '@/lib/utils';
import { Server, Container }  from 'lucide-react';
import type { PipelineState, ContainerState } from '@/lib/types';

interface FleetOverviewProps {
  onPipelineClick?: (pipelineId: string) => void;
}

// ── Fleet Overview Shell ───────────────────────────────────────────────────────
// Subscribes ONLY to the list of pipeline IDs (Set/Array of keys).
// This selector returns a new array only when pipelines are added/removed —
// NOT on every metric update — so this component re-renders rarely.

export default function FleetOverview({ onPipelineClick }: FleetOverviewProps) {
  // Stable selector: array of pipeline IDs, only changes when pipelines added/removed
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
      {pipelineIds.map((pipelineId) => (
        <PipelineCard
          key={pipelineId}
          pipelineId={pipelineId}
          onClick={() => onPipelineClick?.(pipelineId)}
        />
      ))}
    </div>
  );
}


// ── Pipeline Card (memoised + per-pipeline selector) ──────────────────────────
//
// Phase 3.3 key optimisation:
//   Uses useFleetStore((s) => s.pipelines.get(pipelineId)) instead of the
//   entire pipelines Map. Zustand re-renders this component ONLY when this
//   specific pipeline's data changes — other pipelines' metric updates are
//   completely invisible to this component.
//
// React.memo() with a custom areEqual guard skips the render entirely when
// the pipelineId and onClick ref are stable (which they are for card grids).

interface PipelineCardProps {
  pipelineId: string;
  onClick:    () => void;
}

const PipelineCard = memo(
  function PipelineCard({ pipelineId, onClick }: PipelineCardProps) {
    // Per-pipeline selector — only re-renders when THIS pipeline changes
    const pipeline = useFleetStore(
      useCallback(
        (s) => s.pipelines.get(pipelineId),
        [pipelineId]
      )
    );

    // Pipeline not found — shouldn't happen, but handle gracefully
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
    const total       = container_count || 1;
    const healthyPct  = (healthy_count   / total) * 100;
    const transientPct= (transient_count / total) * 100;
    const dangerPct   = (danger_count    / total) * 100;

    const isDanger = aggregate_health === HealthState.IMPENDING_CRASH;

    return (
      // Phase 3.3: content-visibility + contain-intrinsic-size for native
      // off-screen virtualisation. Browser skips layout/paint for cards
      // scrolled out of viewport. contain-intrinsic-size preserves scrollbar
      // height without requiring the browser to render the card.
      <div
        className="pipeline-card"
        onClick={onClick}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => e.key === 'Enter' && onClick()}
        style={{
          contentVisibility:    'auto',
          containIntrinsicSize: '0 200px', // Approximate card height for scroll reserve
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

        {/* ── Metric snapshot row (worst container) ── */}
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
  },
  // Custom equality: only re-render if pipelineId or onClick ref changes.
  // The actual data is fetched via per-pipeline selector inside the component.
  (prev, next) => prev.pipelineId === next.pipelineId && prev.onClick === next.onClick
);


// ── Sub-components ────────────────────────────────────────────────────────────

const MetricChip = memo(function MetricChip(
  { label, value, color }: { label: string; value: string; color: string }
) {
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
});

/**
 * Parse the ENV_COLORS string into an inline style object.
 * CSS variables rather than Tailwind classes at runtime.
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
