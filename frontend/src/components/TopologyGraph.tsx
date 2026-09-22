'use client';

/**
 * Pulse Dashboard — Interactive Topology Graph
 *
 * React Flow directed graph: pipelines → containers with live health coloring.
 * Pipeline nodes on the left, container nodes on the right, animated edges.
 *
 * Features:
 *   - MiniMap (dark themed, bottom-right)
 *   - Controls (zoom in/out, fit view)
 *   - Background dot grid
 *   - fitView on mount — auto-zooms to show all nodes
 *   - nodesDraggable — users can rearrange layout
 *   - Edges animated and colored by container health state
 *   - Node selection callbacks to MetricCharts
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

// ── Custom Node: Pipeline ─────────────────────────────────────────────────────

function PipelineNode({ data }: { data: TopologyNodeData }) {
  const healthColor =
    data.health === HealthState.IMPENDING_CRASH ? '#e94560' :
    data.health === HealthState.TRANSIENT_SPIKE  ? '#f9e2af' : '#a6e3a1';

  return (
    <div
      className="pulse-pipeline-node"
      style={{ borderColor: healthColor }}
    >
      <Handle type="source" position={Position.Right} style={{ background: healthColor, border: 'none' }} />

      <div style={{ fontSize: '13px', fontWeight: 700, color: 'var(--pulse-text)', marginBottom: '4px' }}>
        {data.label}
      </div>

      {data.environment && (
        <div
          style={{
            display:         'inline-block',
            fontSize:        '10px',
            fontWeight:      600,
            padding:         '1px 7px',
            borderRadius:    '999px',
            backgroundColor: 'rgba(255,255,255,0.06)',
            color:           'var(--pulse-subtext)',
            marginBottom:    '4px',
            textTransform:   'uppercase',
            letterSpacing:   '0.06em',
          }}
        >
          {data.environment}
        </div>
      )}

      <div style={{ fontSize: '11px', color: 'var(--pulse-muted)' }}>
        {data.container_count} container{data.container_count !== 1 ? 's' : ''}
      </div>
    </div>
  );
}

// ── Custom Node: Container ────────────────────────────────────────────────────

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
        outline: selected ? `2px solid ${borderColor}` : 'none',
        outlineOffset: '2px',
      }}
    >
      <Handle type="target" position={Position.Left} style={{ background: borderColor, border: 'none' }} />

      {/* Container name */}
      <div
        style={{
          fontSize:   '12px',
          fontWeight: 600,
          color:      'var(--pulse-text)',
          fontFamily: 'var(--font-mono)',
          marginBottom: '6px',
          whiteSpace:   'nowrap',
          overflow:     'hidden',
          textOverflow: 'ellipsis',
          maxWidth:     '160px',
        }}
      >
        {shortId(data.label)}
      </div>

      {/* CPU + Memory */}
      <div style={{ display: 'flex', gap: '8px', marginBottom: '6px' }}>
        {data.cpu !== undefined && (
          <span style={{ fontSize: '11px', fontFamily: 'var(--font-mono)', color: '#e94560' }}>
            CPU {formatPercent(data.cpu)}
          </span>
        )}
        {data.memory !== undefined && (
          <span style={{ fontSize: '11px', fontFamily: 'var(--font-mono)', color: '#89b4fa' }}>
            {formatMB(data.memory)}
          </span>
        )}
      </div>

      {/* Health dot + confidence */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
        <span
          style={{
            width: '8px', height: '8px',
            borderRadius: '50%',
            backgroundColor: borderColor,
            display: 'inline-block',
            flexShrink: 0,
          }}
        />
        {data.confidence !== undefined && (
          <span style={{ fontSize: '10px', color: 'var(--pulse-muted)', fontFamily: 'var(--font-mono)' }}>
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

// ── Main Component ────────────────────────────────────────────────────────────

export default function TopologyGraph({ onContainerSelect }: TopologyGraphProps) {
  const pipelines = useFleetStore((s) => s.pipelines);

  // Build React Flow nodes and edges from the store
  const { nodes, edges } = useMemo(() => {
    const nodes: Node[] = [];
    const edges: Edge[] = [];

    let pipelineIndex = 0;

    for (const pipeline of pipelines.values()) {
      const pid = pipeline.config.pipeline_id;

      // Pipeline node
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

        // Container node
        nodes.push({
          id:       nodeId,
          type:     'containerNode',
          position: {
            x: 400,
            y: pipelineIndex * 220 + containerIndex * 110,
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

        // Animated edge: pipeline → container, colored by container health
        edges.push({
          id:       `edge-${pid}-${cid}`,
          source:   `pipeline-${pid}`,
          target:   nodeId,
          animated: true,
          style:    { stroke: STATE_COLORS[container.health], strokeWidth: 2 },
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
        // Extract pipeline_id and container_id from the node id
        // node.id = "container-<container_id>"
        const cid = node.id.replace('container-', '');
        // Find which pipeline owns this container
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
          color:          'var(--pulse-muted)',
          fontSize:       '14px',
        }}
      >
        No topology data — connect a pipeline agent to see the graph.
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
          return STATE_COLORS[data.health] ?? '#585b70';
        }}
        maskColor="rgba(26, 26, 46, 0.7)"
        style={{ background: 'var(--pulse-surface)' }}
      />
      <Controls showInteractive={false} />
      <Background
        variant={BackgroundVariant.Dots}
        gap={20}
        size={1}
        color="rgba(255,255,255,0.04)"
      />
    </ReactFlow>
  );
}
