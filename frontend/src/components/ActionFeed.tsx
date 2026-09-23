'use client';

/**
 * Pulse Dashboard — Action Feed
 *
 * Scrolling audit log of all autonomous remediation events.
 * New actions slide in at the top. Color-coded left border by result.
 *
 * Props:
 *   pipelineFilter — if set, only show actions for this pipeline
 *   maxItems       — max items to render (default: 50)
 *
 * Data source: useFleetStore().getRecentActions(maxItems)
 * Empty state: <EmptyState> when no actions recorded
 */

import { useRef, useEffect }   from 'react';
import { RotateCcw, ArrowUpCircle, ArrowDownCircle, Zap, ScrollText } from 'lucide-react';
import { useFleetStore }        from '@/stores/fleetStore';
import EmptyState               from './EmptyState';
import { ACTION_RESULT_COLORS } from '@/lib/constants';
import { formatTimestamp, formatTimeAgo, formatPercent } from '@/lib/utils';

interface ActionFeedProps {
  pipelineFilter?: string;
  maxItems?:       number;
}

// ── Action type icon + label mapping ─────────────────────────────────────────

function getActionMeta(actionType: string): { icon: React.ReactNode; label: string } {
  const t = actionType.toLowerCase();
  if (t.includes('restart'))    return { icon: <RotateCcw    size={14} />, label: 'Restart Container' };
  if (t.includes('scale_up'))   return { icon: <ArrowUpCircle  size={14} />, label: 'Scale Up' };
  if (t.includes('scale_down')) return { icon: <ArrowDownCircle size={14} />, label: 'Scale Down' };
  return { icon: <Zap size={14} />, label: actionType };
}

// ── Result styles ─────────────────────────────────────────────────────────────

interface ResultStyle {
  borderColor: string;
  bgColor:     string;
  badgeColor:  string;
  badgeText:   string;
}

const RESULT_STYLES: Record<string, ResultStyle> = {
  success: {
    borderColor: '#a6e3a1',
    bgColor:     'rgba(166, 227, 161, 0.04)',
    badgeColor:  'rgba(166, 227, 161, 0.15)',
    badgeText:   'var(--pulse-healthy)',
  },
  failed: {
    borderColor: '#e94560',
    bgColor:     'rgba(233, 69, 96, 0.04)',
    badgeColor:  'rgba(233, 69, 96, 0.15)',
    badgeText:   'var(--pulse-danger)',
  },
  suppressed: {
    borderColor: '#f9e2af',
    bgColor:     'rgba(249, 226, 175, 0.04)',
    badgeColor:  'rgba(249, 226, 175, 0.15)',
    badgeText:   'var(--pulse-transient)',
  },
  cooldown: {
    borderColor: '#585b70',
    bgColor:     'rgba(88, 91, 112, 0.04)',
    badgeColor:  'rgba(88, 91, 112, 0.15)',
    badgeText:   'var(--pulse-muted)',
  },
};

function getResultStyle(result: string): ResultStyle {
  return RESULT_STYLES[result.toLowerCase()] ?? RESULT_STYLES['cooldown'];
}

// ── Main Component ────────────────────────────────────────────────────────────

export default function ActionFeed({ pipelineFilter, maxItems = 50 }: ActionFeedProps) {
  const actions = useFleetStore((s) => s.getRecentActions(maxItems));
  const feedRef = useRef<HTMLDivElement>(null);
  const prevCountRef = useRef(0);

  // Filter by pipeline if requested
  const filtered = pipelineFilter
    ? actions.filter((a) => a.pipeline_id === pipelineFilter)
    : actions;

  // Auto-scroll to top when new actions arrive (only if user is at top)
  useEffect(() => {
    if (filtered.length > prevCountRef.current) {
      const feed = feedRef.current;
      if (feed && feed.scrollTop < 80) {
        feed.scrollTo({ top: 0, behavior: 'smooth' });
      }
    }
    prevCountRef.current = filtered.length;
  }, [filtered.length]);

  if (filtered.length === 0) {
    return (
      <EmptyState
        icon={<ScrollText size={36} />}
        title="No actions recorded yet"
        description="The fleet is calm ☁️ — remediation events will appear here as the ML engine detects and responds to anomalies."
      />
    );
  }

  return (
    <div
      ref={feedRef}
      style={{
        display:       'flex',
        flexDirection: 'column',
        gap:           '0.5rem',
        maxHeight:     '480px',
        overflowY:     'auto',
        paddingRight:  '2px',
      }}
    >
      {filtered.map((action, idx) => {
        const { icon, label } = getActionMeta(action.action_type);
        const rs = getResultStyle(action.result);
        const isNew = idx === 0;

        return (
          <div
            key={`${action.timestamp}-${action.container_id}-${idx}`}
            style={{
              display:         'flex',
              alignItems:      'stretch',
              gap:             0,
              borderRadius:    '8px',
              overflow:        'hidden',
              backgroundColor: rs.bgColor,
              border:          '1px solid rgba(255,255,255,0.04)',
              animation:       isNew ? 'slideIn 0.3s ease-out' : undefined,
            }}
          >
            {/* Left color stripe */}
            <div
              style={{
                width:           '4px',
                flexShrink:      0,
                backgroundColor: rs.borderColor,
              }}
            />

            {/* Content */}
            <div
              style={{
                flex:    1,
                padding: '0.625rem 0.875rem',
                display: 'flex',
                alignItems: 'center',
                gap: '0.75rem',
                flexWrap: 'wrap',
              }}
            >
              {/* Action icon + label */}
              <div
                style={{
                  display:    'flex',
                  alignItems: 'center',
                  gap:        '5px',
                  color:      rs.borderColor,
                  minWidth:   '130px',
                }}
              >
                {icon}
                <span style={{ fontSize: '12px', fontWeight: 600 }}>{label}</span>
              </div>

              {/* Pipeline / container */}
              <div style={{ flex: 1, minWidth: '160px' }}>
                <div style={{ fontSize: '12px', color: 'var(--pulse-text)', fontFamily: 'var(--font-mono)' }}>
                  {action.pipeline_id.slice(0, 14)}
                </div>
                <div style={{ fontSize: '11px', color: 'var(--pulse-muted)', fontFamily: 'var(--font-mono)' }}>
                  {action.container_name || action.container_id.slice(0, 12)}
                </div>
              </div>

              {/* Confidence bar */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: '3px', minWidth: '60px' }}>
                <span style={{ fontSize: '10px', color: 'var(--pulse-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  Confidence
                </span>
                <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                  <div
                    style={{
                      height:          '4px',
                      width:           '48px',
                      borderRadius:    '2px',
                      backgroundColor: 'rgba(255,255,255,0.08)',
                      overflow:        'hidden',
                    }}
                  >
                    <div
                      style={{
                        height:          '100%',
                        width:           `${Math.round(action.confidence * 100)}%`,
                        backgroundColor: rs.borderColor,
                        borderRadius:    '2px',
                        transition:      'width 0.3s ease',
                      }}
                    />
                  </div>
                  <span style={{ fontSize: '10px', color: 'var(--pulse-subtext)', fontFamily: 'var(--font-mono)' }}>
                    {Math.round(action.confidence * 100)}%
                  </span>
                </div>
              </div>

              {/* Result badge */}
              <div
                style={{
                  padding:         '2px 8px',
                  borderRadius:    '999px',
                  backgroundColor: rs.badgeColor,
                  color:           rs.badgeText,
                  fontSize:        '11px',
                  fontWeight:      600,
                  textTransform:   'capitalize',
                  whiteSpace:      'nowrap',
                }}
              >
                {action.result}
              </div>

              {/* Timestamp */}
              <div style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                <div style={{ fontSize: '11px', color: 'var(--pulse-subtext)', fontFamily: 'var(--font-mono)' }}>
                  {formatTimestamp(action.timestamp)}
                </div>
                <div style={{ fontSize: '10px', color: 'var(--pulse-muted)' }}>
                  {formatTimeAgo(action.timestamp)}
                </div>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
