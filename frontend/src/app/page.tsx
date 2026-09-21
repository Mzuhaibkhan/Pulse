'use client';

/**
 * Pulse Dashboard — Main Page (Phase 3 shell)
 *
 * Mounts the layout shell: Sidebar + Header + main content area.
 * Initialises the WebSocket connection and pipes callbacks into Zustand.
 * Also fetches pipeline configs from REST on first load.
 *
 * Phase 4 will replace the placeholder content with the 4 dashboard views.
 */

import { useEffect }         from 'react';
import Sidebar               from '@/components/Sidebar';
import Header                from '@/components/Header';
import { CardSkeleton }      from '@/components/LoadingSkeleton';
import EmptyState            from '@/components/EmptyState';
import { useWebSocket }      from '@/hooks/useWebSocket';
import { useFleetStore }     from '@/stores/fleetStore';
import { API_URL }           from '@/lib/constants';
import { Server }            from 'lucide-react';

export default function Home() {
  const handleMetric     = useFleetStore((s) => s.handleMetric);
  const handlePrediction = useFleetStore((s) => s.handlePrediction);
  const handleAction     = useFleetStore((s) => s.handleAction);
  const setPipelines     = useFleetStore((s) => s.setPipelines);
  const pipelines        = useFleetStore((s) => s.pipelines);

  // ── WebSocket connection ─────────────────────────────────────────────
  const { status, messageCount } = useWebSocket({
    onMetric:     handleMetric,
    onPrediction: handlePrediction,
    onAction:     handleAction,
  });

  // ── REST API: load pipeline configs on mount ─────────────────────────
  useEffect(() => {
    fetch(`${API_URL}/pipelines`)
      .then((r) => r.json())
      .then(setPipelines)
      .catch((err) => console.warn('[API] Failed to load pipelines:', err));
  }, [setPipelines]);

  const hasPipelines = pipelines.size > 0;

  return (
    <div style={{ display: 'flex', width: '100%', minHeight: '100vh' }}>
      {/* Fixed 64px sidebar */}
      <Sidebar />

      {/* Main content: ml-16 offset for sidebar */}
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
        <main style={{ flex: 1, padding: '1.5rem', overflowY: 'auto' }}>

          {/* Phase 3 — design system verification section */}
          <section id="fleet" style={{ marginBottom: '2.5rem' }}>
            <SectionHeading title="Fleet Overview" subtitle="All registered pipelines" />

            {!hasPipelines ? (
              <EmptyState
                icon={<Server size={36} />}
                title="No pipelines registered yet"
                description="Connect a Pulse agent to a pipeline to start seeing real-time container health data here."
              />
            ) : (
              <CardSkeleton />
            )}
          </section>

          <section id="topology" style={{ marginBottom: '2.5rem' }}>
            <SectionHeading title="Topology Graph" subtitle="Pipeline → container relationships" />
            <div
              className="glass-card"
              style={{ height: '360px', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
            >
              <EmptyState
                icon={<Server size={32} />}
                title="Topology view coming in Phase 4"
                description="The interactive React Flow graph will render here."
              />
            </div>
          </section>

          <section id="charts" style={{ marginBottom: '2.5rem' }}>
            <SectionHeading title="Live Charts" subtitle="Real-time metric time-series" />
            <div
              className="glass-card"
              style={{ height: '280px', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
            >
              <EmptyState
                icon={<Server size={32} />}
                title="Charts coming in Phase 4"
                description="Recharts area charts will render here once pipeline data is connected."
              />
            </div>
          </section>

          <section id="actions">
            <SectionHeading title="Action Feed" subtitle="Autonomous remediation log" />
            <div
              className="glass-card"
              style={{ padding: '1.5rem' }}
            >
              <EmptyState
                icon={<Server size={32} />}
                title="No actions recorded yet"
                description="Remediation events will appear here as the ML engine detects and responds to anomalies."
              />
            </div>
          </section>

        </main>
      </div>
    </div>
  );
}

// ── Sub-component: section heading ────────────────────────────────────────────

function SectionHeading({ title, subtitle }: { title: string; subtitle: string }) {
  return (
    <div style={{ marginBottom: '1rem' }}>
      <h2
        style={{
          fontSize:   '1.125rem',
          fontWeight: 700,
          color:      'var(--pulse-text)',
          margin:     0,
        }}
      >
        {title}
      </h2>
      <p
        style={{
          fontSize: '0.8125rem',
          color:    'var(--pulse-muted)',
          margin:   '2px 0 0 0',
        }}
      >
        {subtitle}
      </p>
    </div>
  );
}
