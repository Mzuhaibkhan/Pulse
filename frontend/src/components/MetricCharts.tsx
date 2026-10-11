'use client';

/**
 * Pulse Dashboard — Live Metric Charts
 *
 * 3 stacked Recharts AreaCharts showing real-time telemetry for a selected container.
 * Charts auto-update as new MetricPoints arrive via WebSocket → Zustand.
 *
 * Charts:
 *   1. CPU Utilization  — red gradient area, 0–100% Y-axis
 *   2. Memory Usage     — blue gradient area, 0–limit MB Y-axis
 *   3. Network I/O      — green (RX) + purple (TX) overlay areas, auto-scaled
 *
 * Data windowing: only the last CHART_VISIBLE_POINTS (100) from metrics_history
 * are rendered, keeping animations smooth even with a 200-point buffer.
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
          padding:        '3rem',
          textAlign:      'center',
          color:          'var(--pulse-muted)',
          fontSize:       '14px',
        }}
      >
        Waiting for telemetry data from{' '}
        <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--pulse-subtext)' }}>
          {container?.container_name ?? containerId}
        </span>
        …
      </div>
    );
  }

  // Slice to visible window — oldest points scroll off the left edge
  const data = container.metrics_history.slice(-CHART_VISIBLE_POINTS);
  const memLimit = container.last_metric?.memory_limit_mb ?? 0;

  // Shared tooltip style
  const tooltipStyle = {
    contentStyle: {
      background:  '#16213e',
      border:      '1px solid rgba(255,255,255,0.08)',
      borderRadius: '8px',
      fontSize:    '12px',
      color:       '#cdd6f4',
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
    stroke:        '#585b70',
    fontSize:      10,
    tick:          { fill: '#585b70' },
  };

  const cartesianGrid = (
    <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
  );

  const containerLabel = container.container_name || containerId;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>

      {/* ── Section heading ── */}
      <div>
        <h3 style={{ fontSize: '13px', fontWeight: 600, color: 'var(--pulse-subtext)', margin: 0 }}>
          Metrics for
        </h3>
        <p style={{ fontSize: '14px', fontWeight: 700, color: 'var(--pulse-text)', margin: '2px 0 0 0', fontFamily: 'var(--font-mono)' }}>
          {containerLabel}
        </p>
      </div>

      {/* ── Chart 1: CPU Utilization ── */}
      <ChartCard title="CPU Utilization" color={CHART_COLORS.cpu}>
        <ResponsiveContainer width="100%" height={180}>
          <AreaChart data={data} margin={{ top: 4, right: 12, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="cpuGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor={CHART_COLORS.cpu} stopOpacity={0.35} />
                <stop offset="95%" stopColor={CHART_COLORS.cpu} stopOpacity={0} />
              </linearGradient>
            </defs>
            {cartesianGrid}
            <XAxis {...xAxisProps} />
            <YAxis
              domain={[0, 100]}
              tickFormatter={(v) => `${v}%`}
              stroke="#585b70"
              fontSize={10}
              width={40}
              tick={{ fill: '#585b70' }}
            />
            <Tooltip
              {...tooltipStyle}
              formatter={(v) => [`${(Number(v) || 0).toFixed(1)}%`, 'CPU']}
            />
            <Area
              type="monotone"
              dataKey="cpu"
              stroke={CHART_COLORS.cpu}
              fill="url(#cpuGradient)"
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </ChartCard>

      {/* ── Chart 2: Memory Usage ── */}
      <ChartCard title="Memory Usage" color={CHART_COLORS.memory}>
        <ResponsiveContainer width="100%" height={180}>
          <AreaChart data={data} margin={{ top: 4, right: 12, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="memGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor={CHART_COLORS.memory} stopOpacity={0.35} />
                <stop offset="95%" stopColor={CHART_COLORS.memory} stopOpacity={0} />
              </linearGradient>
            </defs>
            {cartesianGrid}
            <XAxis {...xAxisProps} />
            <YAxis
              domain={[0, memLimit > 0 ? memLimit : 'auto']}
              tickFormatter={(v) => formatMB(v)}
              stroke="#585b70"
              fontSize={10}
              width={55}
              tick={{ fill: '#585b70' }}
            />
            <Tooltip
              {...tooltipStyle}
              formatter={(v) => [formatMB(Number(v) || 0), 'Memory']}
            />
            <Area
              type="monotone"
              dataKey="memory"
              stroke={CHART_COLORS.memory}
              fill="url(#memGradient)"
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </ChartCard>

      {/* ── Chart 3: Network I/O ── */}
      <ChartCard title="Network I/O" color={CHART_COLORS.network_rx}>
        <ResponsiveContainer width="100%" height={180}>
          <AreaChart data={data} margin={{ top: 4, right: 12, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="rxGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor={CHART_COLORS.network_rx} stopOpacity={0.3} />
                <stop offset="95%" stopColor={CHART_COLORS.network_rx} stopOpacity={0} />
              </linearGradient>
              <linearGradient id="txGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor={CHART_COLORS.network_tx} stopOpacity={0.3} />
                <stop offset="95%" stopColor={CHART_COLORS.network_tx} stopOpacity={0} />
              </linearGradient>
            </defs>
            {cartesianGrid}
            <XAxis {...xAxisProps} />
            <YAxis
              tickFormatter={(v) => formatBytes(v)}
              stroke="#585b70"
              fontSize={10}
              width={60}
              tick={{ fill: '#585b70' }}
            />
            <Tooltip
              {...tooltipStyle}
              formatter={(v, name) => [formatBytes(Number(v) || 0), name === 'network_rx' ? 'RX' : 'TX']}
            />
            <Legend
              iconType="circle"
              iconSize={8}
              formatter={(value) => (
                <span style={{ fontSize: '11px', color: 'var(--pulse-subtext)' }}>
                  {value === 'network_rx' ? 'RX (inbound)' : 'TX (outbound)'}
                </span>
              )}
            />
            <Area
              type="monotone"
              dataKey="network_rx"
              stroke={CHART_COLORS.network_rx}
              fill="url(#rxGradient)"
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
            <Area
              type="monotone"
              dataKey="network_tx"
              stroke={CHART_COLORS.network_tx}
              fill="url(#txGradient)"
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </ChartCard>
    </div>
  );
}

// ── Chart Card wrapper ────────────────────────────────────────────────────────

function ChartCard({
  title,
  color,
  children,
}: {
  title:    string;
  color:    string;
  children: React.ReactNode;
}) {
  return (
    <div
      className="glass-card"
      style={{ padding: '1rem 1.25rem' }}
    >
      <div
        style={{
          display:     'flex',
          alignItems:  'center',
          gap:         '7px',
          marginBottom: '0.75rem',
        }}
      >
        {/* Color indicator dot */}
        <div style={{ width: '8px', height: '8px', borderRadius: '50%', backgroundColor: color, flexShrink: 0 }} />
        <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--pulse-subtext)', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
          {title}
        </span>
      </div>
      {children}
    </div>
  );
}
