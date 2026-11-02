'use client';

/**
 * Pulse Dashboard — Action Feed (Autonomous Remediation Log)
 * Polite Chaos Aesthetic: Editorial audit stream, razor-thin indicator stripes,
 * precision mono typography, and tactile status pills.
 */

import { useRef, useEffect }   from 'react';
import { RotateCcw, ArrowUpCircle, ArrowDownCircle, Zap, ScrollText } from 'lucide-react';
import { useFleetStore }        from '@/stores/fleetStore';
import EmptyState               from './EmptyState';
import { formatTimestamp, formatTimeAgo } from '@/lib/utils';

interface ActionFeedProps {
  pipelineFilter?: string;
  maxItems?:       number;
}

function getActionMeta(actionType: string): { icon: React.ReactNode; label: string } {
  const t = actionType.toLowerCase();
  if (t.includes('restart'))    return { icon: <RotateCcw     size={13} />, label: 'RESTART CONTAINER' };
  if (t.includes('scale_up'))   return { icon: <ArrowUpCircle  size={13} />, label: 'SCALE UP COMPUTE' };
  if (t.includes('scale_down')) return { icon: <ArrowDownCircle size={13} />, label: 'SCALE DOWN COMPUTE' };
  return { icon: <Zap size={13} />, label: actionType.toUpperCase() };
}

interface ResultStyle {
  borderColor: string;
  bgColor:     string;
  badgeBg:     string;
  badgeColor:  string;
}

const RESULT_STYLES: Record<string, ResultStyle> = {
  success: {
    borderColor: 'var(--pulse-healthy)',
    bgColor:     'rgba(52, 211, 153, 0.03)',
    badgeBg:     'rgba(52, 211, 153, 0.12)',
    badgeColor:  'var(--pulse-healthy)',
  },
  failed: {
    borderColor: 'var(--base-500)',
    bgColor:     'rgba(255, 110, 20, 0.04)',
    badgeBg:     'rgba(255, 110, 20, 0.15)',
    badgeColor:  'var(--base-500)',
  },
  suppressed: {
    borderColor: 'var(--pulse-transient)',
    bgColor:     'rgba(251, 191, 36, 0.03)',
    badgeBg:     'rgba(251, 191, 36, 0.12)',
    badgeColor:  'var(--pulse-transient)',
  },
  cooldown: {
    borderColor: 'var(--base-300)',
    bgColor:     'rgba(140, 126, 119, 0.03)',
    badgeBg:     'rgba(140, 126, 119, 0.12)',
    badgeColor:  'var(--base-200)',
  },
};

function getResultStyle(result: string): ResultStyle {
  return RESULT_STYLES[result.toLowerCase()] ?? RESULT_STYLES['cooldown'];
}

export default function ActionFeed({ pipelineFilter, maxItems = 50 }: ActionFeedProps) {
  const actions = useFleetStore((s) => s.getRecentActions(maxItems));
  const feedRef = useRef<HTMLDivElement>(null);
  const prevCountRef = useRef(0);

  const filtered = pipelineFilter
    ? actions.filter((a) => a.pipeline_id === pipelineFilter)
    : actions;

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
        title="No remediation actions recorded"
        description="The autonomous agent is standing by. When anomalous metrics or crash states are detected, automated mitigation will stream here."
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
        paddingRight:  '4px',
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
              borderRadius:    '8px',
              overflow:        'hidden',
              backgroundColor: rs.bgColor,
              border:          '1px solid var(--pulse-border)',
              animation:       isNew ? 'slideIn 0.3s cubic-bezier(0.16, 1, 0.3, 1)' : undefined,
              transition:      'all 0.2s ease',
            }}
          >
            {/* Left status color stripe */}
            <div
              style={{
                width:           '3px',
                flexShrink:      0,
                backgroundColor: rs.borderColor,
              }}
            />

            {/* Row Content */}
            <div
              style={{
                flex:       1,
                padding:    '0.75rem 1rem',
                display:    'flex',
                alignItems: 'center',
                gap:        '1rem',
                flexWrap:   'wrap',
              }}
            >
              {/* Action type */}
              <div
                style={{
                  display:    'flex',
                  alignItems: 'center',
                  gap:        '6px',
                  color:      rs.borderColor,
                  minWidth:   '150px',
                }}
              >
                {icon}
                <span
                  style={{
                    fontFamily:    '"PP Pangram Sans", sans-serif',
                    fontSize:      '11px',
                    fontWeight:    800,
                    letterSpacing: '0.06em',
                  }}
                >
                  {label}
                </span>
              </div>

              {/* Target info */}
              <div style={{ flex: 1, minWidth: '160px' }}>
                <div
                  style={{
                    fontSize:      '12px',
                    fontWeight:    700,
                    color:         'var(--base-100)',
                    fontFamily:    '"Geist Mono", monospace',
                  }}
                >
                  {action.pipeline_id.slice(0, 16)}
                </div>
                <div
                  style={{
                    fontSize:      '11px',
                    color:         'var(--base-300)',
                    fontFamily:    '"Geist Mono", monospace',
                  }}
                >
                  {action.container_name || action.container_id.slice(0, 12)}
                </div>
              </div>

              {/* Confidence metric */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: '3px', minWidth: '80px' }}>
                <span
                  style={{
                    fontFamily:    '"Geist Mono", monospace',
                    fontSize:      '9px',
                    color:         'var(--base-300)',
                    textTransform: 'uppercase',
                    letterSpacing: '0.06em',
                  }}
                >
                  CONFIDENCE
                </span>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <div
                    style={{
                      height:          '4px',
                      width:           '50px',
                      borderRadius:    '2px',
                      backgroundColor: 'rgba(255, 255, 255, 0.08)',
                      overflow:        'hidden',
                    }}
                  >
                    <div
                      style={{
                        height:          '100%',
                        width:           `${Math.round(action.confidence * 100)}%`,
                        backgroundColor: rs.borderColor,
                        borderRadius:    '2px',
                      }}
                    />
                  </div>
                  <span
                    style={{
                      fontFamily: '"Geist Mono", monospace',
                      fontSize:   '10px',
                      fontWeight: 600,
                      color:      'var(--base-200)',
                    }}
                  >
                    {Math.round(action.confidence * 100)}%
                  </span>
                </div>
              </div>

              {/* Result Capsule */}
              <div
                style={{
                  padding:         '3px 10px',
                  borderRadius:    '999px',
                  backgroundColor: rs.badgeBg,
                  color:           rs.badgeColor,
                  border:          `1px solid ${rs.borderColor}40`,
                  fontFamily:      '"PP Pangram Sans", sans-serif',
                  fontSize:        '10px',
                  fontWeight:      800,
                  textTransform:   'uppercase',
                  letterSpacing:   '0.08em',
                  whiteSpace:      'nowrap',
                }}
              >
                {action.result}
              </div>

              {/* Timestamp */}
              <div style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                <div
                  style={{
                    fontSize:      '11px',
                    fontWeight:    600,
                    color:         'var(--base-200)',
                    fontFamily:    '"Geist Mono", monospace',
                  }}
                >
                  {formatTimestamp(action.timestamp)}
                </div>
                <div
                  style={{
                    fontSize:      '10px',
                    color:         'var(--base-300)',
                    fontFamily:    '"Geist Mono", monospace',
                  }}
                >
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
