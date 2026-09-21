'use client';

/**
 * Pulse Dashboard — Loading Skeleton Components
 *
 * Shimmer placeholder cards shown while initial data loads from the REST API.
 * Uses the `.skeleton` CSS class from globals.css for the animated shimmer effect.
 *
 * Variants:
 *   CardSkeleton  — 4-column grid matching pipeline card shape
 *   ChartSkeleton — Full-width shimmer block matching chart area height
 *   FeedSkeleton  — Stacked thin shimmer bars matching action feed items
 */

// ── Shared skeleton block ─────────────────────────────────────────────────────

function SkeletonBlock({
  width  = '100%',
  height = '16px',
  style  = {},
}: {
  width?:  string;
  height?: string;
  style?:  React.CSSProperties;
}) {
  return (
    <div
      className="skeleton"
      style={{ width, height, borderRadius: '8px', ...style }}
    />
  );
}

// ── CardSkeleton — pipeline card grid ────────────────────────────────────────

export function CardSkeleton() {
  return (
    <div
      style={{
        display:             'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))',
        gap:                 '1rem',
      }}
    >
      {Array.from({ length: 4 }).map((_, i) => (
        <div
          key={i}
          style={{
            backgroundColor: 'color-mix(in srgb, var(--pulse-surface) 80%, transparent)',
            border:          '1px solid rgba(255, 255, 255, 0.05)',
            borderRadius:    '12px',
            padding:         '1.25rem',
            display:         'flex',
            flexDirection:   'column',
            gap:             '0.75rem',
          }}
        >
          {/* Pipeline name */}
          <SkeletonBlock height="20px" width="65%" />

          {/* Environment tag */}
          <SkeletonBlock height="14px" width="30%" />

          {/* Health bar */}
          <SkeletonBlock height="8px" />

          {/* Metric values row */}
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <SkeletonBlock height="40px" width="50%" />
            <SkeletonBlock height="40px" width="50%" />
          </div>

          {/* Footer */}
          <SkeletonBlock height="12px" width="45%" />
        </div>
      ))}
    </div>
  );
}

// ── ChartSkeleton — full-width chart area ─────────────────────────────────────

export function ChartSkeleton() {
  return (
    <div
      style={{
        backgroundColor: 'color-mix(in srgb, var(--pulse-surface) 80%, transparent)',
        border:          '1px solid rgba(255, 255, 255, 0.05)',
        borderRadius:    '12px',
        padding:         '1.5rem',
        display:         'flex',
        flexDirection:   'column',
        gap:             '1rem',
      }}
    >
      {/* Chart title */}
      <SkeletonBlock height="20px" width="30%" />

      {/* Chart body */}
      <SkeletonBlock height="240px" />

      {/* Legend row */}
      <div style={{ display: 'flex', gap: '1rem' }}>
        {Array.from({ length: 4 }).map((_, i) => (
          <SkeletonBlock key={i} height="12px" width="80px" />
        ))}
      </div>
    </div>
  );
}

// ── FeedSkeleton — action feed list ──────────────────────────────────────────

export function FeedSkeleton() {
  return (
    <div
      style={{
        backgroundColor: 'color-mix(in srgb, var(--pulse-surface) 80%, transparent)',
        border:          '1px solid rgba(255, 255, 255, 0.05)',
        borderRadius:    '12px',
        padding:         '1.25rem',
        display:         'flex',
        flexDirection:   'column',
        gap:             '0.625rem',
      }}
    >
      {/* Section title */}
      <SkeletonBlock height="18px" width="35%" style={{ marginBottom: '0.5rem' }} />

      {/* Feed rows */}
      {Array.from({ length: 6 }).map((_, i) => (
        <div
          key={i}
          style={{
            display:        'flex',
            alignItems:     'center',
            gap:            '0.75rem',
            padding:        '0.625rem',
            borderRadius:   '8px',
            backgroundColor: 'rgba(255,255,255,0.02)',
          }}
        >
          {/* Color stripe */}
          <div
            className="skeleton"
            style={{ width: '4px', height: '36px', borderRadius: '4px', flexShrink: 0 }}
          />
          {/* Text content */}
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <SkeletonBlock height="13px" width="55%" />
            <SkeletonBlock height="11px" width="35%" />
          </div>
          {/* Timestamp */}
          <SkeletonBlock height="11px" width="60px" />
        </div>
      ))}
    </div>
  );
}
