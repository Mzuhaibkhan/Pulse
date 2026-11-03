'use client';

/**
 * Pulse Dashboard — Main Orchestrator Page
 * Polite Chaos Aesthetic: Editorial hierarchy, bold index numbering,
 * stark soot backgrounds, and high-impact typography.
 */

import { useEffect, useState }   from 'react';
import Sidebar                   from '@/components/Sidebar';
import Header                    from '@/components/Header';
import FleetOverview             from '@/components/FleetOverview';
import TopologyGraph             from '@/components/TopologyGraph';
import MetricCharts              from '@/components/MetricCharts';
import ActionFeed                from '@/components/ActionFeed';
import { useWebSocket }          from '@/hooks/useWebSocket';
import { useFleetStore }         from '@/stores/fleetStore';
import { API_URL }               from '@/lib/constants';

interface SelectedContainer {
  pipelineId:  string;
  containerId: string;
}

export default function Home() {
  const setPipelines = useFleetStore((s) => s.setPipelines);
  const [selected, setSelected] = useState<SelectedContainer | null>(null);

  const { status, messageCount } = useWebSocket();

  useEffect(() => {
    fetch(`${API_URL}/pipelines`)
      .then((r) => r.json())
      .then(setPipelines)
      .catch((err) => console.warn('[API] Failed to load pipelines:', err));
  }, [setPipelines]);

  const pipelines = useFleetStore((s) => s.pipelines);
  useEffect(() => {
    if (!selected && pipelines.size > 0) {
      for (const pipeline of pipelines.values()) {
        for (const container of pipeline.containers.values()) {
          setSelected({
            pipelineId:  pipeline.config.pipeline_id,
            containerId: container.container_id,
          });
          return;
        }
      }
    }
  }, [pipelines, selected]);

  const handleContainerSelect = (pipelineId: string, containerId: string) => {
    setSelected({ pipelineId, containerId });
  };

  return (
    <div style={{ display: 'flex', width: '100%', minHeight: '100vh', backgroundColor: 'var(--pulse-base)' }}>

      {/* Fixed Architectural 68px Sidebar */}
      <Sidebar />

      {/* Main Content Area */}
      <div
        style={{
          marginLeft:    '68px',
          flex:          1,
          display:       'flex',
          flexDirection: 'column',
          minHeight:     '100vh',
        }}
      >
        {/* Sticky Header */}
        <Header wsStatus={status} messageCount={messageCount} />

        {/* Page Canvas */}
        <main
          style={{
            flex:          1,
            padding:       '2.25rem 2.5rem',
            overflowY:     'auto',
            display:       'flex',
            flexDirection: 'column',
            gap:           '3rem',
            maxWidth:      '1900px',
            width:         '100%',
            margin:        '0 auto',
          }}
        >

          {/* ── Section 1: Fleet Radar ── */}
          <section id="fleet">
            <SectionHeading
              index="01"
              title="Fleet Radar"
              subtitle="All registered pipelines and active container clusters"
            />
            <FleetOverview onPipelineClick={(pid) => {
              const pipeline = pipelines.get(pid);
              if (pipeline) {
                const first = pipeline.containers.values().next().value;
                if (first) handleContainerSelect(pid, first.container_id);
              }
            }} />
          </section>

          {/* ── Section 2 + 3: Topology Graph (60%) + Live Telemetry (40%) ── */}
          <section
            id="topology"
            style={{
              display:             'grid',
              gridTemplateColumns: 'minmax(0, 1.4fr) minmax(0, 1fr)',
              gap:                 '1.5rem',
              minHeight:           '460px',
            }}
          >
            {/* Topology Graph */}
            <div
              style={{
                backgroundColor: 'var(--pulse-surface)',
                border:          '1px solid var(--pulse-border)',
                borderRadius:    '12px',
                overflow:        'hidden',
                position:        'relative',
                display:         'flex',
                flexDirection:   'column',
              }}
            >
              <div
                style={{
                  padding:      '1.25rem 1.5rem 0.75rem',
                  borderBottom: '1px solid var(--pulse-border)',
                }}
              >
                <SectionHeading
                  index="02"
                  title="Cluster Topology"
                  subtitle="Pipeline → container dependency graph"
                  compact
                />
              </div>
              <div style={{ height: '400px', flex: 1 }}>
                <TopologyGraph onContainerSelect={handleContainerSelect} />
              </div>
            </div>

            {/* Metric Charts */}
            <div
              id="charts"
              style={{
                backgroundColor: 'var(--pulse-surface)',
                border:          '1px solid var(--pulse-border)',
                borderRadius:    '12px',
                padding:         '1.25rem 1.5rem',
                overflowY:       'auto',
                maxHeight:       '480px',
              }}
            >
              {selected ? (
                <MetricCharts
                  pipelineId={selected.pipelineId}
                  containerId={selected.containerId}
                />
              ) : (
                <div
                  style={{
                    display:        'flex',
                    flexDirection:  'column',
                    alignItems:     'center',
                    justifyContent: 'center',
                    height:         '100%',
                    color:          'var(--base-300)',
                    fontFamily:     '"Geist Mono", monospace',
                    fontSize:       '12px',
                    textAlign:      'center',
                    padding:        '3rem',
                    gap:            '8px',
                  }}
                >
                  <span style={{ color: 'var(--base-500)', fontSize: '18px' }}>✦</span>
                  <span>SELECT A NODE IN THE TOPOLOGY GRAPH TO STREAM TELEMETRY</span>
                </div>
              )}
            </div>
          </section>

          {/* ── Section 4: Autonomous Remediation Feed ── */}
          <section id="actions">
            <SectionHeading
              index="03"
              title="Audit Log"
              subtitle="Autonomous remediation and self-healing action stream"
            />
            <div
              style={{
                backgroundColor: 'var(--pulse-surface)',
                border:          '1px solid var(--pulse-border)',
                borderRadius:    '12px',
                padding:         '1.5rem',
              }}
            >
              <ActionFeed maxItems={50} />
            </div>
          </section>

        </main>
      </div>
    </div>
  );
}

// ── Sub-component: Polite Chaos Section Heading ──────────────────────────────

function SectionHeading({
  index,
  title,
  subtitle,
  compact = false,
}: {
  index?:   string;
  title:    string;
  subtitle: string;
  compact?: boolean;
}) {
  return (
    <div style={{ marginBottom: compact ? '0.5rem' : '1.25rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        {index && (
          <span
            style={{
              fontFamily:    '"Geist Mono", monospace',
              fontSize:      compact ? '10px' : '11px',
              fontWeight:    700,
              color:         'var(--base-500)',
              letterSpacing: '0.08em',
            }}
          >
            [{index}]
          </span>
        )}
        <h2
          style={{
            fontFamily:    '"Big Shoulders Display", sans-serif',
            fontSize:      compact ? '1.35rem' : '1.85rem',
            fontWeight:    900,
            color:         'var(--base-100)',
            textTransform: 'uppercase',
            letterSpacing: '-0.02em',
            margin:        0,
            lineHeight:    1,
          }}
        >
          {title}
        </h2>
      </div>
      <p
        style={{
          fontFamily:    '"PP Neue Montreal", sans-serif',
          fontSize:      compact ? '12px' : '13px',
          color:         'var(--base-300)',
          margin:        '4px 0 0 0',
          letterSpacing: '0.01em',
        }}
      >
        {subtitle}
      </p>
    </div>
  );
}
