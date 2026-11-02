'use client';

/**
 * Pulse Dashboard — Pipeline Detail Drill-Down View
 * Polite Chaos Aesthetic: Editorial layout, high-impact headings,
 * tactile data tables with mono metrics, and responsive telemetry drilldown.
 */

import { useState }        from 'react';
import { useRouter }       from 'next/navigation';
import { ArrowLeft, Layers, Server, Activity } from 'lucide-react';

import { useFleetStore }   from '@/stores/fleetStore';
import MetricCharts        from './MetricCharts';
import ActionFeed          from './ActionFeed';
import StatusBadge         from './StatusBadge';
import EmptyState          from './EmptyState';
import { HealthState, type ContainerState } from '@/lib/types';
import { STATE_COLORS }    from '@/lib/constants';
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

  if (!pipeline) {
    return (
      <div
        style={{
          display:        'flex',
          flexDirection:  'column',
          alignItems:     'center',
          justifyContent: 'center',
          height:         '60vh',
          gap:            '1.25rem',
          textAlign:      'center',
        }}
      >
        <span
          style={{
            fontFamily:    '"Big Shoulders Display", sans-serif',
            fontSize:      '5rem',
            fontWeight:    900,
            color:         'var(--base-500)',
            lineHeight:    1,
          }}
        >
          404
        </span>
        <p style={{ color: 'var(--base-200)', fontSize: '1rem', fontFamily: '"Geist Mono", monospace' }}>
          PIPELINE <span style={{ color: 'var(--base-500)' }}>[{pipelineId}]</span> NOT LOCATED
        </p>
        <button
          onClick={() => router.push('/')}
          className="pc-button"
          style={{ marginTop: '0.5rem' }}
        >
          <span className="pc-button-icon">
            <ArrowLeft size={10} />
          </span>
          <span>RETURN TO FLEET RADAR</span>
        </button>
      </div>
    );
  }

  const { config, aggregate_health, containers, container_count } = pipeline;
  const containerList = Array.from(containers.values());
  const effectiveSelected = selectedContainerId ?? containerList[0]?.container_id ?? null;
  const envStyle = getEnvStyle(config.environment);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.75rem' }}>

      {/* ── Section 1: Editorial Header Card ── */}
      <div
        style={{
          backgroundColor: 'var(--pulse-surface)',
          border:          '1px solid var(--pulse-border)',
          borderRadius:    '12px',
          padding:         '1.75rem 2rem',
        }}
      >
        {/* Back Link */}
        <button
          onClick={() => router.push('/')}
          style={{
            display:         'inline-flex',
            alignItems:      'center',
            gap:             '6px',
            background:      'none',
            border:          'none',
            color:           'var(--base-300)',
            fontFamily:      '"Geist Mono", monospace',
            fontSize:        '11px',
            fontWeight:      600,
            letterSpacing:   '0.06em',
            textTransform:   'uppercase',
            cursor:          'pointer',
            padding:         '0 0 1rem 0',
            transition:      'color 0.15s ease',
          }}
          onMouseEnter={(e) => (e.currentTarget.style.color = 'var(--base-500)')}
          onMouseLeave={(e) => (e.currentTarget.style.color = 'var(--base-300)')}
        >
          <ArrowLeft size={12} />
          <span>[ BACK TO RADAR ]</span>
        </button>

        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', flexWrap: 'wrap', gap: '1.5rem' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', marginBottom: '0.5rem' }}>
              <h1
                style={{
                  fontFamily:    '"Big Shoulders Display", sans-serif',
                  fontSize:      '2.25rem',
                  fontWeight:    900,
                  color:         'var(--base-100)',
                  letterSpacing: '-0.02em',
                  textTransform: 'uppercase',
                  margin:        0,
                  lineHeight:    1,
                }}
              >
                {config.display_name}
              </h1>
              <span className="env-tag" style={envStyle}>
                {config.environment}
              </span>
            </div>

            <div
              style={{
                display:       'flex',
                gap:           '1.5rem',
                fontFamily:    '"Geist Mono", monospace',
                fontSize:      '12px',
                color:         'var(--base-300)',
              }}
            >
              <span>
                HOST: <strong style={{ color: 'var(--base-100)' }}>{config.host}:{config.port}</strong>
              </span>
              <span style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                <Layers size={12} />
                <span>{container_count} CONTAINER{container_count !== 1 ? 'S' : ''}</span>
              </span>
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: '6px' }}>
            <span
              style={{
                fontFamily:    '"Geist Mono", monospace',
                fontSize:      '10px',
                color:         'var(--base-300)',
                textTransform: 'uppercase',
                letterSpacing: '0.08em',
              }}
            >
              AGGREGATE STATUS
            </span>
            <StatusBadge health={aggregate_health} size="lg" />
          </div>
        </div>
      </div>

      {/* ── Section 2: Container Matrix Table ── */}
      <div
        style={{
          backgroundColor: 'var(--pulse-surface)',
          border:          '1px solid var(--pulse-border)',
          borderRadius:    '12px',
          overflow:        'hidden',
        }}
      >
        <div
          style={{
            padding:        '1.25rem 1.5rem 0.75rem',
            borderBottom:   '1px solid var(--pulse-border)',
            display:        'flex',
            justifyContent: 'space-between',
            alignItems:     'center',
          }}
        >
          <h2
            style={{
              fontFamily:    '"Big Shoulders Display", sans-serif',
              fontSize:      '1.3rem',
              fontWeight:    900,
              color:         'var(--base-100)',
              letterSpacing: '-0.02em',
              margin:        0,
              textTransform: 'uppercase',
            }}
          >
            CONTAINER INVENTORY
          </h2>
          <span
            style={{
              fontFamily:    '"Geist Mono", monospace',
              fontSize:      '11px',
              color:         'var(--base-300)',
            }}
          >
            SELECT CONTAINER TO INSPECT TELEMETRY
          </span>
        </div>

        {containerList.length === 0 ? (
          <EmptyState
            icon={<Server size={32} />}
            title="No containers connected"
            description="Waiting for agent telemetry registration from this pipeline."
          />
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid rgba(227, 227, 219, 0.08)', backgroundColor: 'rgba(227, 227, 219, 0.02)' }}>
                  {['CONTAINER ID', 'HEALTH', 'CPU LOAD', 'MEMORY ALLOCATION', 'LAST SYNC', 'ACTION'].map((col) => (
                    <th
                      key={col}
                      style={{
                        padding:       '0.75rem 1.25rem',
                        textAlign:     'left',
                        fontFamily:    '"Geist Mono", monospace',
                        fontSize:      '10px',
                        fontWeight:    700,
                        color:         'var(--base-300)',
                        letterSpacing: '0.08em',
                        whiteSpace:    'nowrap',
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

      {/* ── Section 3: Telemetry Visualizer ── */}
      {effectiveSelected && (
        <div
          style={{
            backgroundColor: 'var(--pulse-surface)',
            border:          '1px solid var(--pulse-border)',
            borderRadius:    '12px',
            padding:         '1.5rem',
          }}
        >
          <MetricCharts
            pipelineId={pipelineId}
            containerId={effectiveSelected}
          />
        </div>
      )}

      {/* ── Section 4: Pipeline Remediation Feed ── */}
      <div
        style={{
          backgroundColor: 'var(--pulse-surface)',
          border:          '1px solid var(--pulse-border)',
          borderRadius:    '12px',
          padding:         '1.5rem',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1rem' }}>
          <h2
            style={{
              fontFamily:    '"Big Shoulders Display", sans-serif',
              fontSize:      '1.3rem',
              fontWeight:    900,
              color:         'var(--base-100)',
              letterSpacing: '-0.02em',
              margin:        0,
              textTransform: 'uppercase',
            }}
          >
            PIPELINE REMEDIATION HISTORY
          </h2>
          <span
            style={{
              fontFamily:    '"Geist Mono", monospace',
              fontSize:      '11px',
              color:         'var(--base-300)',
            }}
          >
            [ FILTERED: {pipelineId} ]
          </span>
        </div>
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
        borderBottom:    '1px solid rgba(227, 227, 219, 0.05)',
        cursor:          'pointer',
        backgroundColor: isSelected
          ? 'rgba(255, 110, 20, 0.08)'
          : isDanger
          ? 'rgba(255, 110, 20, 0.04)'
          : 'transparent',
        transition: 'background-color 0.15s ease',
      }}
      onMouseEnter={(e) => {
        if (!isSelected) (e.currentTarget as HTMLTableRowElement).style.backgroundColor = 'rgba(227, 227, 219, 0.03)';
      }}
      onMouseLeave={(e) => {
        if (!isSelected) (e.currentTarget as HTMLTableRowElement).style.backgroundColor =
          isDanger ? 'rgba(255, 110, 20, 0.04)' : 'transparent';
      }}
    >
      {/* Identifier */}
      <td
        style={{
          padding:       '0.875rem 1.25rem',
          fontFamily:    '"Geist Mono", monospace',
          fontSize:      '12px',
          fontWeight:    700,
          color:         isSelected ? 'var(--base-500)' : 'var(--base-100)',
        }}
      >
        {container.container_name || shortId(container.container_id)}
      </td>

      {/* Health status */}
      <td style={{ padding: '0.875rem 1.25rem' }}>
        <StatusBadge health={container.health} confidence={container.confidence} size="sm" />
      </td>

      {/* CPU */}
      <td style={{ padding: '0.875rem 1.25rem', fontFamily: '"Geist Mono", monospace', fontSize: '12px' }}>
        {m ? (
          <span style={{ color: m.cpu_usage_pct > 85 ? 'var(--base-500)' : 'var(--base-100)', fontWeight: 600 }}>
            {formatPercent(m.cpu_usage_pct)}
          </span>
        ) : (
          <span style={{ color: 'var(--base-300)' }}>—</span>
        )}
      </td>

      {/* Memory */}
      <td style={{ padding: '0.875rem 1.25rem', fontSize: '12px', color: 'var(--base-200)', fontFamily: '"Geist Mono", monospace' }}>
        {m ? `${formatMB(m.memory_usage_mb)} / ${formatMB(m.memory_limit_mb)}` : '—'}
      </td>

      {/* Last Sync */}
      <td style={{ padding: '0.875rem 1.25rem', fontSize: '11px', color: 'var(--base-300)', fontFamily: '"Geist Mono", monospace' }}>
        {container.last_updated ? formatTimeAgo(container.last_updated) : '—'}
      </td>

      {/* Inspect button */}
      <td style={{ padding: '0.875rem 1.25rem' }}>
        <button
          onClick={(e) => { e.stopPropagation(); onClick(); }}
          style={{
            padding:         '3px 10px',
            fontSize:        '10px',
            fontFamily:      '"PP Pangram Sans", sans-serif',
            fontWeight:      800,
            letterSpacing:   '0.06em',
            textTransform:   'uppercase',
            backgroundColor: isSelected ? 'var(--base-500)' : 'transparent',
            color:           isSelected ? 'var(--base-400)' : 'var(--base-200)',
            border:          `1px solid ${isSelected ? 'var(--base-500)' : 'var(--pulse-border)'}`,
            borderRadius:    '999px',
            cursor:          'pointer',
            transition:      'all 0.15s ease',
            whiteSpace:      'nowrap',
          }}
        >
          {isSelected ? 'ACTIVE' : 'INSPECT'}
        </button>
      </td>
    </tr>
  );
}

function getEnvStyle(env: string): React.CSSProperties {
  const lower = env.toLowerCase();
  if (lower === 'production') {
    return {
      backgroundColor: 'rgba(255, 110, 20, 0.12)',
      color:           'var(--base-500)',
      border:          '1px solid rgba(255, 110, 20, 0.35)',
    };
  }
  if (lower === 'staging') {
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
