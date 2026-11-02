'use client';

/**
 * Pulse Dashboard — Live Metric Charts
 * Polite Chaos Aesthetic: Precision mono telemetry, high-impact safety orange
 * and cobalt area fills, razor-sharp grid lines, and editorial cards.
 */

import type { ReactNode }  from 'react';
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
}                          from 'recharts';
import { format }          from 'date-fns';
import { useFleetStore }   from '@/stores/fleetStore';
import { CHART_COLORS, CHART_VISIBLE_POINTS } from '@/lib/constants';
import { formatBytes, formatMB } from '@/lib/utils';

interface MetricChartsProps {
  containerId: string;
  pipelineId:  string;
}

export default function MetricCharts({ containerId, pipelineId }: MetricChartsProps) {
  const container = useFleetStore((s) => s.getContainer(pipelineId, containerId));

  if (!container || container.metrics_history.length === 0) {
    return (
      <div
        style={{
          padding:        '3rem 1.5rem',
          textAlign:      'center',
          color:          'var(--base-300)',
          fontFamily:     '"Geist Mono", monospace',
          fontSize:       '12px',
          letterSpacing:  '0.05em',
        }}
      >
        AWAITING TELEMETRY STREAM FROM{' '}
        <span style={{ color: 'var(--base-500)', fontWeight: 700 }}>
          {container?.container_name ?? containerId}
        </span>
        ...
      </div>
    );
  }

  const data = container.metrics_history.slice(-CHART_VISIBLE_POINTS);
  const memLimit = container.last_metric?.memory_limit_mb ?? 0;

  const tooltipStyle = {
    contentStyle: {
      backgroundColor: '#1a1614',
      border:          '1px solid rgba(227, 227, 219, 0.15)',
      borderRadius:    '6px',
      fontSize:        '11px',
      fontFamily:      '"Geist Mono", monospace',
      color:           '#e3e3db',
      boxShadow:       '0 8px 24px rgba(0, 0, 0, 0.6)',
    },
    labelFormatter: (label: ReactNode) => {
      if (typeof label === 'string' || typeof label === 'number') {
        try { return format(new Date(label), 'HH:mm:ss'); }
        catch { return String(label); }
      }
      return label;
    },
  };

  const xAxisProps = {
    dataKey:       'timestamp' as const,
    tickFormatter: (ts: string) => {
      try { return format(new Date(ts), 'HH:mm'); }
      catch { return ''; }
    },
    stroke:        '#8c7e77',
    fontSize:      10,
    fontFamily:    '"Geist Mono", monospace',
    tick:          { fill: '#8c7e77' },
  };

  const cartesianGrid = (
    <CartesianGrid strokeDasharray="2 4" stroke="rgba(227, 227, 219, 0.05)" />
  );

  const containerLabel = container.container_name || containerId;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>

      {/* ── Heading ── */}
      <div style={{ borderBottom: '1px solid rgba(227, 227, 219, 0.08)', paddingBottom: '0.75rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <h3
            style={{
              fontFamily:    '"Big Shoulders Display", sans-serif',
              fontSize:      '1.3rem',
              fontWeight:    900,
              color:         'var(--base-100)',
              letterSpacing: '-0.02em',
              textTransform: 'uppercase',
              margin:        0,
            }}
          >
            CONTAINER TELEMETRY
          </h3>
          <span
            style={{
              fontFamily:    '"Geist Mono", monospace',
              fontSize:      '10px',
              fontWeight:    700,
              color:         'var(--base-500)',
              backgroundColor: 'rgba(255, 110, 20, 0.1)',
              padding:       '2px 8px',
              borderRadius:  '4px',
              letterSpacing: '0.06em',
            }}
          >
            LIVE STREAM
          </span>
        </div>
        <p
          style={{
            fontFamily:    '"Geist Mono", monospace',
            fontSize:      '12px',
            color:         'var(--base-300)',
            margin:        '4px 0 0 0',
          }}
        >
          TARGET: <span style={{ color: 'var(--base-100)' }}>{containerLabel}</span>
        </p>
      </div>

      {/* ── Chart 1: CPU Utilization (Polite Chaos Safety Orange) ── */}
      <ChartCard title="CPU UTILIZATION" color={CHART_COLORS.cpu} index="01">
        <ResponsiveContainer width="100%" height={160}>
          <AreaChart data={data} margin={{ top: 6, right: 10, left: -10, bottom: 0 }}>
            <defs>
              <linearGradient id="pcCpuGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor={CHART_COLORS.cpu} stopOpacity={0.4} />
                <stop offset="95%" stopColor={CHART_COLORS.cpu} stopOpacity={0} />
              </linearGradient>
            </defs>
            {cartesianGrid}
            <XAxis {...xAxisProps} />
            <YAxis
              domain={[0, 100]}
              tickFormatter={(v) => `${v}%`}
              stroke="#8c7e77"
              fontSize={10}
              fontFamily='"Geist Mono", monospace'
              width={38}
              tick={{ fill: '#8c7e77' }}
            />
            <Tooltip
              {...tooltipStyle}
              formatter={(v) => [`${(Number(v) || 0).toFixed(1)}%`, 'CPU']}
            />
            <Area
              type="monotone"
              dataKey="cpu"
              stroke={CHART_COLORS.cpu}
              fill="url(#pcCpuGradient)"
              strokeWidth={1.5}
              dot={false}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </ChartCard>

      {/* ── Chart 2: Memory Usage (Polite Chaos Slate Cobalt) ── */}
      <ChartCard title="MEMORY ALLOCATION" color={CHART_COLORS.memory} index="02">
        <ResponsiveContainer width="100%" height={160}>
          <AreaChart data={data} margin={{ top: 6, right: 10, left: -10, bottom: 0 }}>
            <defs>
              <linearGradient id="pcMemGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor={CHART_COLORS.memory} stopOpacity={0.45} />
                <stop offset="95%" stopColor={CHART_COLORS.memory} stopOpacity={0} />
              </linearGradient>
            </defs>
            {cartesianGrid}
            <XAxis {...xAxisProps} />
            <YAxis
              domain={[0, memLimit > 0 ? memLimit : 'auto']}
              tickFormatter={(v) => formatMB(v)}
              stroke="#8c7e77"
              fontSize={10}
              fontFamily='"Geist Mono", monospace'
              width={50}
              tick={{ fill: '#8c7e77' }}
            />
            <Tooltip
              {...tooltipStyle}
              formatter={(v) => [formatMB(Number(v) || 0), 'Memory']}
            />
            <Area
              type="monotone"
              dataKey="memory"
              stroke={CHART_COLORS.memory}
              fill="url(#pcMemGradient)"
              strokeWidth={1.5}
              dot={false}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </ChartCard>

      {/* ── Chart 3: Network I/O (Emerald & Violet) ── */}
      <ChartCard title="NETWORK TRAFFIC I/O" color={CHART_COLORS.network_rx} index="03">
        <ResponsiveContainer width="100%" height={160}>
          <AreaChart data={data} margin={{ top: 6, right: 10, left: -10, bottom: 0 }}>
            <defs>
              <linearGradient id="pcRxGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor={CHART_COLORS.network_rx} stopOpacity={0.35} />
                <stop offset="95%" stopColor={CHART_COLORS.network_rx} stopOpacity={0} />
              </linearGradient>
              <linearGradient id="pcTxGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor={CHART_COLORS.network_tx} stopOpacity={0.35} />
                <stop offset="95%" stopColor={CHART_COLORS.network_tx} stopOpacity={0} />
              </linearGradient>
            </defs>
            {cartesianGrid}
            <XAxis {...xAxisProps} />
            <YAxis
              tickFormatter={(v) => formatBytes(v)}
              stroke="#8c7e77"
              fontSize={10}
              fontFamily='"Geist Mono", monospace'
              width={55}
              tick={{ fill: '#8c7e77' }}
            />
            <Tooltip
              {...tooltipStyle}
              formatter={(v, name) => [formatBytes(Number(v) || 0), name === 'network_rx' ? 'RX (IN)' : 'TX (OUT)']}
            />
            <Legend
              iconType="circle"
              iconSize={6}
              formatter={(value) => (
                <span
                  style={{
                    fontFamily:    '"Geist Mono", monospace',
                    fontSize:      '10px',
                    letterSpacing: '0.04em',
                    color:         'var(--base-200)',
                  }}
                >
                  {value === 'network_rx' ? 'RX (INBOUND)' : 'TX (OUTBOUND)'}
                </span>
              )}
            />
            <Area
              type="monotone"
              dataKey="network_rx"
              stroke={CHART_COLORS.network_rx}
              fill="url(#pcRxGradient)"
              strokeWidth={1.5}
              dot={false}
              isAnimationActive={false}
            />
            <Area
              type="monotone"
              dataKey="network_tx"
              stroke={CHART_COLORS.network_tx}
              fill="url(#pcTxGradient)"
              strokeWidth={1.5}
              dot={false}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </ChartCard>
    </div>
  );
}

// ── Chart Card Wrapper ────────────────────────────────────────────────────────

function ChartCard({
  title,
  color,
  index,
  children,
}: {
  title:    string;
  color:    string;
  index:    string;
  children: React.ReactNode;
}) {
  return (
    <div
      style={{
        backgroundColor: 'var(--pulse-surface)',
        border:          '1px solid var(--pulse-border)',
        borderRadius:    '8px',
        padding:         '1rem 1.25rem',
      }}
    >
      <div
        style={{
          display:         'flex',
          alignItems:      'center',
          justifyContent:  'space-between',
          marginBottom:    '0.75rem',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <div
            style={{
              width:           '6px',
              height:          '6px',
              borderRadius:    '50%',
              backgroundColor: color,
              boxShadow:       `0 0 8px ${color}`,
            }}
          />
          <span
            style={{
              fontFamily:    '"PP Pangram Sans", sans-serif',
              fontSize:      '11px',
              fontWeight:    800,
              color:         'var(--base-100)',
              textTransform: 'uppercase',
              letterSpacing: '0.08em',
            }}
          >
            {title}
          </span>
        </div>
        <span
          style={{
            fontFamily:    '"Geist Mono", monospace',
            fontSize:      '10px',
            color:         'var(--base-300)',
            letterSpacing: '0.06em',
          }}
        >
          [{index}]
        </span>
      </div>
      {children}
    </div>
  );
}
