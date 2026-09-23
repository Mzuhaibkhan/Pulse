'use client';

/**
 * Pulse Dashboard — Main Dashboard Page (Phase 4)
 *
 * Orchestrator page: initialises WebSocket, wires data to Zustand store,
 * and renders the 4 dashboard views in the spec layout.
 *
 * Layout:
 *   [Full-width] FleetOverview cards grid
 *   [60% | 40%]  TopologyGraph | MetricCharts (selected container)
 *   [Full-width] ActionFeed
 *
 * Container selection state is local — clicking a node in Topology or a
 * card in FleetOverview sets selectedContainer, switching MetricCharts.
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
  const handleMetric     = useFleetStore((s) => s.handleMetric);
  const handlePrediction = useFleetStore((s) => s.handlePrediction);
  const handleAction     = useFleetStore((s) => s.handleAction);
  const setPipelines     = useFleetStore((s) => s.setPipelines);

  const [selected, setSelected] = useState<SelectedContainer | null>(null);

  // ── WebSocket — single connection for all data ──
  const { status, messageCount } = useWebSocket({
    onMetric:     handleMetric,
    onPrediction: handlePrediction,
    onAction:     handleAction,
  });

  // ── REST: load pipeline registry on mount ──
  useEffect(() => {
    fetch(`${API_URL}/pipelines`)
      .then((r) => r.json())
      .then(setPipelines)
      .catch((err) => console.warn('[API] Failed to load pipelines:', err));
  }, [setPipelines]);

  // Auto-select first available container if nothing is selected yet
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
    <div style={{ display: 'flex', width: '100%', minHeight: '100vh' }}>

      {/* Fixed 64px sidebar */}
      <Sidebar />

      {/* Main content — offset for sidebar */}
      <div
        style={{
          marginLeft:    '64px',
          flex:          1,
          display:       'flex',
          flexDirection: 'column',
          minHeight:     '100vh',
        }}
      >
        {/* Sticky header */}
        <Header wsStatus={status} messageCount={messageCount} />

        {/* Page body */}
        <main
          style={{
            flex:      1,
            padding:   '1.5rem',
            overflowY: 'auto',
            display:   'flex',
            flexDirection: 'column',
            gap:       '2rem',
          }}
        >

          {/* ── Section 1: Fleet Overview ── */}
          <section id="fleet">
            <SectionHeading
              title="Fleet Overview"
              subtitle="All registered pipelines and their containers"
            />
            <FleetOverview onPipelineClick={(pid) => {
              // Select the first container in this pipeline
              const pipeline = pipelines.get(pid);
              if (pipeline) {
                const first = pipeline.containers.values().next().value;
                if (first) handleContainerSelect(pid, first.container_id);
              }
            }} />
          </section>

          {/* ── Section 2+3: Topology (60%) + Charts (40%) ── */}
          <section
            id="topology"
            style={{
              display: 'grid',
              gridTemplateColumns: '3fr 2fr',
              gap:     '1rem',
              minHeight: '420px',
            }}
          >
            {/* Topology graph */}
            <div
              className="glass-card"
              style={{ overflow: 'hidden', position: 'relative' }}
            >
              <div style={{ padding: '1rem 1.25rem 0.5rem' }}>
                <SectionHeading
                  title="Topology Graph"
                  subtitle="Pipeline → container relationships"
                  compact
                />
              </div>
              <div style={{ height: '360px' }}>
                <TopologyGraph onContainerSelect={handleContainerSelect} />
              </div>
            </div>

            {/* Metric charts */}
            <div
              id="charts"
              className="glass-card"
              style={{ padding: '1rem 1.25rem', overflowY: 'auto', maxHeight: '440px' }}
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
                    alignItems:     'center',
                    justifyContent: 'center',
                    height:         '100%',
                    color:          'var(--pulse-muted)',
                    fontSize:       '13px',
                    textAlign:      'center',
                    padding:        '2rem',
                  }}
                >
                  Click a container node in the topology graph to view its live metrics.
                </div>
              )}
            </div>
          </section>

          {/* ── Section 4: Action Feed ── */}
          <section id="actions">
            <SectionHeading
              title="Action Feed"
              subtitle="Autonomous remediation log"
            />
            <div className="glass-card" style={{ padding: '1.25rem' }}>
              <ActionFeed maxItems={50} />
            </div>
          </section>

        </main>
      </div>
    </div>
  );
}

// ── Sub-component: Section heading ────────────────────────────────────────────

function SectionHeading({
  title,
  subtitle,
  compact = false,
}: {
  title:    string;
  subtitle: string;
  compact?: boolean;
}) {
  return (
    <div style={{ marginBottom: compact ? '0.5rem' : '1rem' }}>
      <h2
        style={{
          fontSize:   compact ? '14px' : '1.125rem',
          fontWeight: 700,
          color:      'var(--pulse-text)',
          margin:     0,
        }}
      >
        {title}
      </h2>
      <p
        style={{
          fontSize: '12px',
          color:    'var(--pulse-muted)',
          margin:   '2px 0 0 0',
        }}
      >
        {subtitle}
      </p>
    </div>
  );
}
