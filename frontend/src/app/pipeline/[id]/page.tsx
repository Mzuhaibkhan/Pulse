'use client';

/**
 * Pulse Dashboard — Pipeline Detail Dynamic Route
 * Polite Chaos Aesthetic: Architectural framing and drill-down views.
 */

import { useParams }            from 'next/navigation';
import { useEffect }            from 'react';
import Sidebar                  from '@/components/Sidebar';
import Header                   from '@/components/Header';
import PipelineDetail           from '@/components/PipelineDetail';
import { useWebSocket }         from '@/hooks/useWebSocket';
import { useFleetStore }        from '@/stores/fleetStore';
import { API_URL }              from '@/lib/constants';

export default function PipelineDetailPage() {
  const params     = useParams();
  const pipelineId = params.id as string;

  const setPipelines = useFleetStore((s) => s.setPipelines);
  const { status, messageCount } = useWebSocket();

  useEffect(() => {
    fetch(`${API_URL}/pipelines`)
      .then((r) => r.json())
      .then(setPipelines)
      .catch((err) => console.warn('[API] Failed to load pipelines:', err));
  }, [setPipelines]);

  return (
    <div style={{ display: 'flex', width: '100%', minHeight: '100vh', backgroundColor: 'var(--pulse-base)' }}>
      {/* 68px Architectural Sidebar */}
      <Sidebar />

      <div style={{ marginLeft: '68px', flex: 1, display: 'flex', flexDirection: 'column', minHeight: '100vh' }}>
        <Header wsStatus={status} messageCount={messageCount} />

        <main
          style={{
            flex:      1,
            padding:   '2.25rem 2.5rem',
            overflowY: 'auto',
            maxWidth:  '1900px',
            width:     '100%',
            margin:    '0 auto',
          }}
        >
          <PipelineDetail pipelineId={pipelineId} />
        </main>
      </div>
    </div>
  );
}
