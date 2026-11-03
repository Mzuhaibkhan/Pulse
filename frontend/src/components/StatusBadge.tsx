'use client';

/**
 * Pulse Dashboard — Health State Badge (Reusable)
 * Polite Chaos Aesthetic: Precision mono font, high-contrast neon status pip,
 * and uppercase editorial tracking.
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
  sm: { fontSize: '11px', dotStyle: { width: '7px',  height: '7px'  }, gap: '6px' },
  md: { fontSize: '12px', dotStyle: { width: '8px',  height: '8px'  }, gap: '7px' },
  lg: { fontSize: '14px', dotStyle: { width: '10px', height: '10px' }, gap: '8px' },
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

  const labelColor =
    health === HealthState.HEALTHY        ? 'var(--pulse-healthy)'  :
    health === HealthState.TRANSIENT_SPIKE? 'var(--pulse-transient)' :
                                            'var(--pulse-danger)';

  return (
    <div
      style={{
        display:    'inline-flex',
        alignItems: 'center',
        gap:        sizing.gap,
      }}
    >
      {/* Status dot */}
      <span className={dotClass} style={sizing.dotStyle} />

      {/* Label */}
      {showLabel && (
        <span
          style={{
            fontFamily:    '"PP Pangram Sans", sans-serif',
            fontSize:      sizing.fontSize,
            fontWeight:    800,
            textTransform: 'uppercase',
            letterSpacing: '0.06em',
            color:         labelColor,
            lineHeight:    1,
          }}
        >
          {label}
        </span>
      )}

      {/* Confidence */}
      {confidence !== undefined && (
        <span
          style={{
            fontFamily:    '"Geist Mono", monospace',
            fontSize:      sizing.fontSize,
            color:         'var(--base-300)',
            lineHeight:    1,
            letterSpacing: '0.02em',
          }}
        >
          [{Math.round(confidence * 100)}%]
        </span>
      )}
    </div>
  );
}
