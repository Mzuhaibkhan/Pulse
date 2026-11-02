'use client';

/**
 * Pulse Dashboard — Loading Skeleton Components
 * Polite Chaos Aesthetic: Dark soot cards with subtle bone shimmer placeholders.
 */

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
      style={{ width, height, borderRadius: '6px', ...style }}
    />
  );
}

export function CardSkeleton() {
  return (
    <div
      style={{
        display:             'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
        gap:                 '1.25rem',
      }}
    >
      {Array.from({ length: 4 }).map((_, i) => (
        <div
          key={i}
          style={{
            backgroundColor: 'var(--pulse-surface)',
            border:          '1px solid var(--pulse-border)',
            borderRadius:    '12px',
            padding:         '1.25rem',
            display:         'flex',
            flexDirection:   'column',
            gap:             '0.875rem',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <SkeletonBlock height="22px" width="60%" />
            <SkeletonBlock height="16px" width="25%" />
          </div>

          <SkeletonBlock height="4px" />

          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <SkeletonBlock height="42px" width="50%" />
            <SkeletonBlock height="42px" width="50%" />
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <SkeletonBlock height="14px" width="35%" />
            <SkeletonBlock height="12px" width="25%" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function ChartSkeleton() {
  return (
    <div
      style={{
        backgroundColor: 'var(--pulse-surface)',
        border:          '1px solid var(--pulse-border)',
        borderRadius:    '12px',
        padding:         '1.5rem',
        display:         'flex',
        flexDirection:   'column',
        gap:             '1rem',
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between' }}>
        <SkeletonBlock height="20px" width="30%" />
        <SkeletonBlock height="16px" width="15%" />
      </div>

      <SkeletonBlock height="240px" />

      <div style={{ display: 'flex', gap: '1rem' }}>
        {Array.from({ length: 3 }).map((_, i) => (
          <SkeletonBlock key={i} height="12px" width="70px" />
        ))}
      </div>
    </div>
  );
}

export function FeedSkeleton() {
  return (
    <div
      style={{
        backgroundColor: 'var(--pulse-surface)',
        border:          '1px solid var(--pulse-border)',
        borderRadius:    '12px',
        padding:         '1.25rem',
        display:         'flex',
        flexDirection:   'column',
        gap:             '0.625rem',
      }}
    >
      <SkeletonBlock height="18px" width="25%" style={{ marginBottom: '0.5rem' }} />

      {Array.from({ length: 6 }).map((_, i) => (
        <div
          key={i}
          style={{
            display:        'flex',
            alignItems:     'center',
            gap:            '0.75rem',
            padding:        '0.75rem',
            borderRadius:   '8px',
            backgroundColor: 'rgba(227, 227, 219, 0.02)',
            border:         '1px solid var(--pulse-border)',
          }}
        >
          <div
            className="skeleton"
            style={{ width: '3px', height: '32px', borderRadius: '2px', flexShrink: 0 }}
          />
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <SkeletonBlock height="13px" width="50%" />
            <SkeletonBlock height="11px" width="30%" />
          </div>
          <SkeletonBlock height="11px" width="70px" />
        </div>
      ))}
    </div>
  );
}
