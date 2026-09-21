'use client';

/**
 * Pulse Dashboard — Health State Badge (Reusable)
 *
 * Displays a colored status dot + label + optional confidence percentage.
 * Used in: FleetOverview cards, TopologyGraph nodes, PipelineDetail view.
 *
 * Props:
 *   health      — HealthState enum value (0 | 1 | 2)
 *   confidence  — 0.0–1.0 float, displayed as "94%" in muted text
 *   size        — 'sm' | 'md' | 'lg' (controls dot and font sizes)
 *   showLabel   — whether to render the text label (default: true)
 */

import { HealthState } from '@/lib/types';
import { STATE_DOT_CLASSES, STATE_LABELS } from '@/lib/constants';

interface StatusBadgeProps {
  health:      HealthState;
  confidence?: number;
  size?:       'sm' | 'md' | 'lg';
  showLabel?:  boolean;
}

const SIZE_CONFIG = {
  sm: { fontSize: '11px', dotStyle: { width: '8px',  height: '8px'  }, gap: '5px' },
  md: { fontSize: '13px', dotStyle: { width: '10px', height: '10px' }, gap: '6px' },
  lg: { fontSize: '15px', dotStyle: { width: '12px', height: '12px' }, gap: '7px' },
} as const;

export default function StatusBadge({
  health,
  confidence,
  size      = 'md',
  showLabel = true,
}: StatusBadgeProps) {
  const sizing   = SIZE_CONFIG[size];
  const dotClass = STATE_DOT_CLASSES[health];
  const label    = STATE_LABELS[health];

  // Text color per state — matches the dot glow color
  const labelColor =
    health === HealthState.HEALTHY        ? 'var(--pulse-healthy)'  :
    health === HealthState.TRANSIENT_SPIKE? 'var(--pulse-transient)' :
                                            'var(--pulse-danger)';

  return (
    <div
      style={{
        display:    'flex',
        alignItems: 'center',
        gap:        sizing.gap,
      }}
    >
      {/* Status dot (uses globals.css classes for glow + animation) */}
      <span className={dotClass} style={sizing.dotStyle} />

      {/* Label */}
      {showLabel && (
        <span
          style={{
            fontSize:   sizing.fontSize,
            fontWeight: 600,
            color:      labelColor,
            lineHeight: 1,
          }}
        >
          {label}
        </span>
      )}

      {/* Confidence percentage */}
      {confidence !== undefined && (
        <span
          style={{
            fontSize:   sizing.fontSize,
            color:      'var(--pulse-muted)',
            fontFamily: 'var(--font-mono)',
            lineHeight: 1,
          }}
        >
          ({Math.round(confidence * 100)}%)
        </span>
      )}
    </div>
  );
}
