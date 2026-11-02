'use client';

/**
 * Pulse Dashboard — Interactive Topology Graph
 * Polite Chaos Aesthetic: Architectural nodes, high-contrast typography,
 * animated energetic flow edges, and tactile mini-map.
 */

import { useCallback, useMemo }          from 'react';
import ReactFlow, {
  MiniMap,
  Controls,
  Background,
  BackgroundVariant,
  type Node,
  type Edge,
  type NodeTypes,
  Handle,
  Position,
}                                        from 'reactflow';
import 'reactflow/dist/style.css';
import '@/styles/topology.css';

import { useFleetStore }                 from '@/stores/fleetStore';
import { STATE_COLORS }                  from '@/lib/constants';
import { HealthState, type TopologyNodeData } from '@/lib/types';
import { formatPercent, formatMB, shortId } from '@/lib/utils';

interface TopologyGraphProps {
  onContainerSelect?: (pipelineId: string, containerId: string) => void;
}

// ── Custom Node: Pipeline Node ────────────────────────────────────────────────

function PipelineNode({ data }: { data: TopologyNodeData }) {
  const healthColor = STATE_COLORS[data.health];

  return (
    <div
      className="pulse-pipeline-node"
      style={{ borderLeft: `3px solid ${healthColor}` }}
    >
      <Handle
        type="source"
        position={Position.Right}
        style={{ background: healthColor, width: 8, height: 8, border: 'none' }}
      />

      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '4px' }}>
        <span
          style={{
            fontFamily:    '"Big Shoulders Display", sans-serif',
            fontSize:      '15px',
            fontWeight:    900,
            color:         'var(--base-100)',
            textTransform: 'uppercase',
            letterSpacing: '0.02em',
          }}
        >
          {data.label}
        </span>
        {data.environment && (
          <span
            style={{
              fontFamily:    '"Geist Mono", monospace',
              fontSize:      '9px',
              fontWeight:    700,
              padding:       '2px 6px',
              borderRadius:  '3px',
              backgroundColor: 'rgba(227, 227, 219, 0.08)',
              color:         'var(--base-200)',
              textTransform: 'uppercase',
              letterSpacing: '0.08em',
            }}
          >
            {data.environment}
          </span>
        )}
      </div>

      <div
        style={{
          fontFamily:    '"Geist Mono", monospace',
          fontSize:      '11px',
          color:         'var(--base-300)',
          letterSpacing: '0.04em',
        }}
      >
        {data.container_count} CONTAINER{data.container_count !== 1 ? 'S' : ''}
      </div>
    </div>
  );
}

// ── Custom Node: Container Node ───────────────────────────────────────────────

function ContainerNode({
  data,
  selected,
}: {
  data: TopologyNodeData;
  selected: boolean;
}) {
  const stateNum = data.health;
  const borderColor = STATE_COLORS[data.health];

  return (
    <div
      className="pulse-container-node"
      data-state={stateNum}
      style={{
        outline: selected ? `2px solid var(--base-500)` : 'none',
        outlineOffset: '2px',
      }}
    >
      <Handle
        type="target"
        position={Position.Left}
        style={{ background: borderColor, width: 8, height: 8, border: 'none' }}
      />

      {/* Container identifier */}
      <div
        style={{
          fontFamily:    '"Geist Mono", monospace',
          fontSize:      '12px',
          fontWeight:    700,
          color:         'var(--base-100)',
          marginBottom:  '6px',
          whiteSpace:    'nowrap',
          overflow:      'hidden',
          textOverflow:  'ellipsis',
          maxWidth:      '165px',
        }}
      >
        {shortId(data.label)}
      </div>

      {/* Telemetry metrics */}
      <div style={{ display: 'flex', gap: '8px', marginBottom: '6px' }}>
        {data.cpu !== undefined && (
          <span
            style={{
              fontFamily:    '"Geist Mono", monospace',
              fontSize:      '11px',
              fontWeight:    600,
              color:         data.cpu > 85 ? 'var(--base-500)' : 'var(--base-200)',
            }}
          >
            CPU {formatPercent(data.cpu)}
          </span>
        )}
        {data.memory !== undefined && (
          <span
            style={{
              fontFamily: '"Geist Mono", monospace',
              fontSize:   '11px',
              color:      'var(--base-300)',
            }}
          >
            {formatMB(data.memory)}
          </span>
        )}
      </div>

      {/* Health status & Confidence */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
          <span
            style={{
              width:           '6px',
              height:          '6px',
              borderRadius:    '50%',
              backgroundColor: borderColor,
              display:         'inline-block',
              flexShrink:      0,
            }}
          />
          <span
            style={{
              fontFamily:    '"PP Pangram Sans", sans-serif',
              fontSize:      '10px',
              fontWeight:    800,
              textTransform: 'uppercase',
              color:         borderColor,
              letterSpacing: '0.04em',
            }}
          >
            {stateNum === 0 ? 'Optimal' : stateNum === 1 ? 'Spike' : 'Crash'}
          </span>
        </div>

        {data.confidence !== undefined && (
          <span
            style={{
              fontFamily: '"Geist Mono", monospace',
              fontSize:   '10px',
              color:      'var(--base-300)',
            }}
          >
            {Math.round(data.confidence * 100)}%
          </span>
        )}
      </div>
    </div>
  );
}

const NODE_TYPES: NodeTypes = {
  pipelineNode:  PipelineNode,
  containerNode: ContainerNode,
};

export default function TopologyGraph({ onContainerSelect }: TopologyGraphProps) {
  const pipelines = useFleetStore((s) => s.pipelines);

  const { nodes, edges } = useMemo(() => {
    const nodes: Node[] = [];
    const edges: Edge[] = [];

    let pipelineIndex = 0;

    for (const pipeline of pipelines.values()) {
      const pid = pipeline.config.pipeline_id;

      nodes.push({
        id:       `pipeline-${pid}`,
        type:     'pipelineNode',
        position: { x: 50, y: pipelineIndex * 220 },
        data:     {
          label:          pipeline.config.display_name,
          type:           'pipeline',
          health:         pipeline.aggregate_health,
          environment:    pipeline.config.environment,
          container_count: pipeline.container_count,
        } satisfies TopologyNodeData,
      });

      let containerIndex = 0;
      for (const container of pipeline.containers.values()) {
        const cid = container.container_id;
        const nodeId = `container-${cid}`;

        nodes.push({
          id:       nodeId,
          type:     'containerNode',
          position: {
            x: 420,
            y: pipelineIndex * 220 + containerIndex * 115,
          },
          data: {
            label:      container.container_name || cid,
            type:       'container',
            health:     container.health,
            cpu:        container.last_metric?.cpu_usage_pct,
            memory:     container.last_metric?.memory_usage_mb,
            confidence: container.confidence,
          } satisfies TopologyNodeData,
        });

        edges.push({
          id:       `edge-${pid}-${cid}`,
          source:   `pipeline-${pid}`,
          target:   nodeId,
          animated: true,
          style:    { stroke: STATE_COLORS[container.health], strokeWidth: 1.5 },
        });

        containerIndex++;
      }

      pipelineIndex++;
    }

    return { nodes, edges };
  }, [pipelines]);

  const onNodeClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      if (node.type === 'containerNode' && onContainerSelect) {
        const cid = node.id.replace('container-', '');
        for (const pipeline of pipelines.values()) {
          if (pipeline.containers.has(cid)) {
            onContainerSelect(pipeline.config.pipeline_id, cid);
            break;
          }
        }
      }
    },
    [pipelines, onContainerSelect],
  );

  if (pipelines.size === 0) {
    return (
      <div
        style={{
          height:         '100%',
          display:        'flex',
          alignItems:     'center',
          justifyContent: 'center',
          color:          'var(--base-300)',
          fontFamily:     '"Geist Mono", monospace',
          fontSize:       '12px',
          letterSpacing:  '0.05em',
        }}
      >
        [ NO TOPOLOGY STREAM AVAILABLE ]
      </div>
    );
  }

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={NODE_TYPES}
      onNodeClick={onNodeClick}
      fitView
      fitViewOptions={{ padding: 0.2 }}
      nodesDraggable
      minZoom={0.3}
      maxZoom={2}
      style={{ background: 'var(--pulse-base)' }}
    >
      <MiniMap
        nodeColor={(n) => {
          const data = n.data as TopologyNodeData;
          return STATE_COLORS[data.health] ?? '#8c7e77';
        }}
        maskColor="rgba(18, 15, 14, 0.75)"
        style={{ background: 'var(--pulse-surface)' }}
      />
      <Controls showInteractive={false} />
      <Background
        variant={BackgroundVariant.Dots}
        gap={22}
        size={1}
        color="rgba(227, 227, 219, 0.06)"
      />
    </ReactFlow>
  );
}
