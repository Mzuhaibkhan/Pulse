'use client';

/**
 * Pulse Dashboard — Pipeline Detail Drill-Down View
 *
 * Detailed view of a single pipeline with 4 sections:
 *   1. Pipeline Header — name, env, host, aggregate health, back button
 *   2. Container Table — sortable rows with health, CPU, memory, last-updated
 *   3. Selected Container Charts — MetricCharts for chosen container
 *   4. Pipeline Action Feed — ActionFeed filtered to this pipeline
 *
 * Props:
 *   pipelineId — from URL params (e.g. /pipeline/dev-local)
 */

import { useState }        from 'react';
import { useRouter }       from 'next/navigation';
import { ArrowLeft, Container, Server } from 'lucide-react';

import { useFleetStore }   from '@/stores/fleetStore';
import MetricCharts        from './MetricCharts';
import ActionFeed          from './ActionFeed';
import StatusBadge         from './StatusBadge';
import EmptyState          from './EmptyState';
import { HealthState, type ContainerState } from '@/lib/types';
import { STATE_COLORS, ENV_COLORS } from '@/lib/constants';
import {
  formatPercent,
  formatMB,
  formatTimeAgo,
  shortId,
} from '@/lib/utils';

interface PipelineDetailProps {
  pipelineId: string;
}

export default function PipelineDetail({ pipelineId }: PipelineDetailProps) {
  const router   = useRouter();
  const pipeline = useFleetStore((s) => s.getPipeline(pipelineId));
  const [selectedContainerId, setSelectedContainerId] = useState<string | null>(null);

  // ── Pipeline not found ────────────────────────────────────────────────
  if (!pipeline) {
    return (
      <div
        style={{
          display:        'flex',
          flexDirection:  'column',
          alignItems:     'center',
          justifyContent: 'center',
          height:         '60vh',
          gap:            '1rem',
        }}
      >
        <div style={{ fontSize: '3rem' }}>🔍</div>
        <p style={{ color: 'var(--pulse-subtext)', fontSize: '1rem' }}>
          Pipeline <code style={{ fontFamily: 'var(--font-mono)', color: 'var(--pulse-primary)' }}>{pipelineId}</code> not found
        </p>
        <button
          onClick={() => router.push('/')}
          style={{
            padding:         '8px 20px',
            backgroundColor: 'var(--pulse-primary)',
            color:           '#fff',
            border:          'none',
            borderRadius:    '8px',
            fontSize:        '14px',
            fontWeight:      600,
            cursor:          'pointer',
          }}
        >
          ← Back to Dashboard
        </button>
      </div>
    );
  }

  const { config, aggregate_health, containers, container_count } = pipeline;
  const containerList = Array.from(containers.values());

  // Auto-select first container if none selected
  const effectiveSelected = selectedContainerId ?? containerList[0]?.container_id ?? null;

  // Environment badge style
  const envStyle = getEnvStyle(config.environment);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>

      {/* ── Section 1: Pipeline Header ── */}
      <div
        className="glass-card"
        style={{ padding: '1.25rem 1.5rem' }}
      >
        {/* Back button */}
        <button
          onClick={() => router.push('/')}
          style={{
            display:    'flex',
            alignItems: 'center',
            gap:        '5px',
            background: 'none',
            border:     'none',
            color:      'var(--pulse-muted)',
            fontSize:   '13px',
            cursor:     'pointer',
            padding:    '0 0 0.75rem 0',
            fontFamily: 'inherit',
          }}
          onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--pulse-text)')}
          onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--pulse-muted)')}
        >
          <ArrowLeft size={14} />
          Back to Dashboard
        </button>

        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', flexWrap: 'wrap', gap: '1rem' }}>
          {/* Left: name + metadata */}
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem', marginBottom: '0.5rem' }}>
              <h1 style={{ fontSize: '1.375rem', fontWeight: 800, color: 'var(--pulse-text)', margin: 0 }}>
                {config.display_name}
              </h1>
              <span className="env-tag" style={envStyle}>
                {config.environment}
              </span>
            </div>
            <div style={{ display: 'flex', gap: '1.5rem', fontSize: '12px', color: 'var(--pulse-muted)' }}>
              <span>
                <strong style={{ color: 'var(--pulse-subtext)' }}>Host:</strong>{' '}
                <span style={{ fontFamily: 'var(--font-mono)' }}>{config.host}:{config.port}</span>
              </span>
              <span style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                <Container size={12} />
                {container_count} container{container_count !== 1 ? 's' : ''}
              </span>
            </div>
          </div>

          {/* Right: aggregate health */}
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: '4px' }}>
            <StatusBadge health={aggregate_health} size="lg" />
          </div>
        </div>
      </div>

      {/* ── Section 2: Container Table ── */}
      <div className="glass-card" style={{ overflow: 'hidden' }}>
        <div style={{ padding: '1rem 1.25rem 0.75rem' }}>
          <h2 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--pulse-text)', margin: 0 }}>
            Containers
          </h2>
        </div>

        {containerList.length === 0 ? (
          <EmptyState
            icon={<Server size={32} />}
            title="No containers yet"
            description="Waiting for telemetry data from this pipeline's agent."
          />
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
                  {['Name', 'Health', 'CPU', 'Memory', 'Last Updated', ''].map((col) => (
                    <th
                      key={col}
                      style={{
                        padding:   '0.625rem 1rem',
                        textAlign: 'left',
                        fontSize:  '11px',
                        fontWeight: 600,
                        color:     'var(--pulse-muted)',
                        textTransform: 'uppercase',
                        letterSpacing: '0.06em',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {containerList.map((c) => (
                  <ContainerRow
                    key={c.container_id}
                    container={c}
                    isSelected={effectiveSelected === c.container_id}
                    onClick={() => setSelectedContainerId(c.container_id)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* ── Section 3: Selected Container Charts ── */}
      {effectiveSelected && (
        <div className="glass-card" style={{ padding: '1.25rem' }}>
          <MetricCharts
            pipelineId={pipelineId}
            containerId={effectiveSelected}
          />
        </div>
      )}

      {/* ── Section 4: Pipeline-filtered Action Feed ── */}
      <div className="glass-card" style={{ padding: '1.25rem' }}>
        <h2 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--pulse-text)', margin: '0 0 0.875rem 0' }}>
          Action History
        </h2>
        <ActionFeed pipelineFilter={pipelineId} maxItems={30} />
      </div>
    </div>
  );
}

// ── Container Table Row ───────────────────────────────────────────────────────

function ContainerRow({
  container,
  isSelected,
  onClick,
}: {
  container:  ContainerState;
  isSelected: boolean;
  onClick:    () => void;
}) {
  const m = container.last_metric;
  const isDanger = container.health === HealthState.IMPENDING_CRASH;
  const healthColor = STATE_COLORS[container.health];

  return (
    <tr
      onClick={onClick}
      style={{
        borderBottom:    '1px solid rgba(255,255,255,0.04)',
        cursor:          'pointer',
        backgroundColor: isSelected
          ? `${healthColor}12`
          : isDanger
          ? 'rgba(233, 69, 96, 0.04)'
          : 'transparent',
        transition: 'background-color 0.15s ease',
      }}
      onMouseEnter={(e) => {
        if (!isSelected) (e.currentTarget as HTMLTableRowElement).style.backgroundColor = 'rgba(255,255,255,0.03)';
      }}
      onMouseLeave={(e) => {
        if (!isSelected) (e.currentTarget as HTMLTableRowElement).style.backgroundColor =
          isDanger ? 'rgba(233, 69, 96, 0.04)' : 'transparent';
      }}
    >
      {/* Name */}
      <td style={{ padding: '0.75rem 1rem', fontFamily: 'var(--font-mono)', fontSize: '12px', color: 'var(--pulse-text)' }}>
        {container.container_name || shortId(container.container_id)}
      </td>

      {/* Health */}
      <td style={{ padding: '0.75rem 1rem' }}>
        <StatusBadge health={container.health} confidence={container.confidence} size="sm" />
      </td>

      {/* CPU */}
      <td style={{ padding: '0.75rem 1rem', fontFamily: 'var(--font-mono)', fontSize: '13px' }}>
        {m ? (
          <span style={{ color: m.cpu_usage_pct > 85 ? 'var(--pulse-danger)' : 'var(--pulse-subtext)' }}>
            {formatPercent(m.cpu_usage_pct)}
          </span>
        ) : (
          <span style={{ color: 'var(--pulse-muted)' }}>—</span>
        )}
      </td>

      {/* Memory */}
      <td style={{ padding: '0.75rem 1rem', fontSize: '12px', color: 'var(--pulse-subtext)', fontFamily: 'var(--font-mono)' }}>
        {m ? `${formatMB(m.memory_usage_mb)} / ${formatMB(m.memory_limit_mb)}` : '—'}
      </td>

      {/* Last Updated */}
      <td style={{ padding: '0.75rem 1rem', fontSize: '11px', color: 'var(--pulse-muted)' }}>
        {container.last_updated ? formatTimeAgo(container.last_updated) : '—'}
      </td>

      {/* View Charts button */}
      <td style={{ padding: '0.75rem 1rem' }}>
        <button
          onClick={(e) => { e.stopPropagation(); onClick(); }}
          style={{
            padding:         '4px 10px',
            fontSize:        '11px',
            fontWeight:      600,
            backgroundColor: isSelected ? 'rgba(233, 69, 96, 0.15)' : 'rgba(255,255,255,0.05)',
            color:           isSelected ? 'var(--pulse-primary)' : 'var(--pulse-subtext)',
            border:          `1px solid ${isSelected ? 'rgba(233,69,96,0.3)' : 'rgba(255,255,255,0.08)'}`,
            borderRadius:    '6px',
            cursor:          'pointer',
            whiteSpace:      'nowrap',
          }}
        >
          View Charts
        </button>
      </td>
    </tr>
  );
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function getEnvStyle(env: string): React.CSSProperties {
  const lower = env.toLowerCase();
  if (lower === 'production') return {
    backgroundColor: 'rgba(233, 69, 96, 0.15)',
    color:           'var(--pulse-danger)',
    border:          '1px solid rgba(233, 69, 96, 0.3)',
  };
  if (lower === 'staging') return {
    backgroundColor: 'rgba(249, 226, 175, 0.15)',
    color:           'var(--pulse-transient)',
    border:          '1px solid rgba(249, 226, 175, 0.3)',
  };
  return {
    backgroundColor: 'rgba(137, 180, 250, 0.15)',
    color:           'var(--pulse-blue)',
    border:          '1px solid rgba(137, 180, 250, 0.3)',
  };
}
