'use client';

// ══════════════════════════════════════════════════════════════
// StatusBadge — Reusable health state badge with dot + label
// ══════════════════════════════════════════════════════════════

import { HealthState } from '@/lib/types';
import { STATE_DOT_CLASSES, STATE_LABELS } from '@/lib/constants';

interface StatusBadgeProps {
  health: HealthState;
  confidence?: number;        // 0.0–1.0 float shown as percentage
  size?: 'sm' | 'md' | 'lg'; // default: 'md'
  showLabel?: boolean;        // default: true
}

const SIZE_MAP = {
  sm: { dot: '0.5rem', fontSize: '0.7rem' },
  md: { dot: '0.75rem', fontSize: '0.8rem' },
  lg: { dot: '1rem', fontSize: '0.9rem' },
};

export default function StatusBadge({
  health,
  confidence,
  size = 'md',
  showLabel = true,
}: StatusBadgeProps) {
  const dotClass = STATE_DOT_CLASSES[health];
  const label = STATE_LABELS[health];
  const { fontSize } = SIZE_MAP[size];

  const colorMap: Record<HealthState, string> = {
    [HealthState.HEALTHY]:         'var(--pulse-healthy)',
    [HealthState.TRANSIENT_SPIKE]: 'var(--pulse-transient)',
    [HealthState.IMPENDING_CRASH]: 'var(--pulse-danger)',
  };

  return (
    <div
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '0.375rem',
      }}
    >
      <span className={`status-dot ${dotClass}`} />
      {showLabel && (
        <span style={{ fontSize, fontWeight: 500, color: colorMap[health] }}>
          {label}
        </span>
      )}
      {confidence !== undefined && (
        <span style={{ fontSize: '0.7rem', color: 'var(--pulse-muted)' }}>
          ({Math.round(confidence * 100)}%)
        </span>
      )}
    </div>
  );
}
