'use client';

/**
 * Pulse Dashboard — Pipeline Detail Dynamic Route
 *
 * Route: /pipeline/[id]
 * Reads the pipeline ID from URL params, checks the Zustand store,
 * and renders PipelineDetail or a "not found" fallback.
 *
 * This is a client component because it reads from the Zustand fleet store
 * which is populated via the WebSocket connection on the main page.
 */

import { useParams, useRouter } from 'next/navigation';
import { useEffect }            from 'react';
import Sidebar                  from '@/components/Sidebar';
import Header                   from '@/components/Header';
import PipelineDetail           from '@/components/PipelineDetail';
import { useWebSocket }         from '@/hooks/useWebSocket';
import { useFleetStore }        from '@/stores/fleetStore';
import { API_URL }              from '@/lib/constants';

export default function PipelineDetailPage() {
  const params     = useParams();
  const router     = useRouter();
  const pipelineId = params.id as string;

  const handleMetric     = useFleetStore((s) => s.handleMetric);
  const handlePrediction = useFleetStore((s) => s.handlePrediction);
  const handleAction     = useFleetStore((s) => s.handleAction);
  const setPipelines     = useFleetStore((s) => s.setPipelines);
  const pipeline         = useFleetStore((s) => s.getPipeline(pipelineId));

  // Maintain WebSocket connection on this page too — store is shared (singleton)
  const { status, messageCount } = useWebSocket({
    onMetric:     handleMetric,
    onPrediction: handlePrediction,
    onAction:     handleAction,
  });

  // Ensure pipeline registry is loaded (in case user navigates directly to URL)
  useEffect(() => {
    fetch(`${API_URL}/pipelines`)
      .then((r) => r.json())
      .then(setPipelines)
      .catch((err) => console.warn('[API] Failed to load pipelines:', err));
  }, [setPipelines]);

  return (
    <div style={{ display: 'flex', width: '100%', minHeight: '100vh' }}>
      <Sidebar />

      <div style={{ marginLeft: '64px', flex: 1, display: 'flex', flexDirection: 'column', minHeight: '100vh' }}>
        <Header wsStatus={status} messageCount={messageCount} />

        <main style={{ flex: 1, padding: '1.5rem', overflowY: 'auto' }}>
          <PipelineDetail pipelineId={pipelineId} />
        </main>
      </div>
    </div>
  );
}
