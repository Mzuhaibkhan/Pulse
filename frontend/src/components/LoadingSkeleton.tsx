'use client';

// ══════════════════════════════════════════════════════════════
// LoadingSkeleton — Shimmer placeholder cards for initial load
// ══════════════════════════════════════════════════════════════

// ── Single shimmer block ──

interface ShimmerProps {
  width?: string;
  height?: string;
  style?: React.CSSProperties;
}

function Shimmer({ width = '100%', height = '1rem', style }: ShimmerProps) {
  return (
    <div
      className="skeleton"
      style={{ width, height, borderRadius: '0.375rem', ...style }}
    />
  );
}

// ── Pipeline card skeleton ──

export function CardSkeleton() {
  return (
    <div
      style={{
        padding: '1.25rem',
        borderRadius: '0.75rem',
        border: '1px solid rgba(255,255,255,0.05)',
        backgroundColor: 'var(--pulse-surface)',
        display: 'flex',
        flexDirection: 'column',
        gap: '0.75rem',
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <Shimmer width="55%" height="1.25rem" />
        <Shimmer width="1rem" height="1rem" style={{ borderRadius: '50%' }} />
      </div>
      <Shimmer width="35%" height="1.1rem" />
      <Shimmer width="60%" height="0.875rem" />
      <Shimmer width="45%" height="2rem" />
      <Shimmer width="70%" height="0.75rem" />
    </div>
  );
}

// ── Chart area skeleton ──

interface ChartSkeletonProps {
  height?: number;
}

export function ChartSkeleton({ height = 300 }: ChartSkeletonProps) {
  return (
    <div
      style={{
        padding: '1.25rem',
        borderRadius: '0.75rem',
        border: '1px solid rgba(255,255,255,0.05)',
        backgroundColor: 'var(--pulse-surface)',
      }}
    >
      <Shimmer width="40%" height="1.125rem" style={{ marginBottom: '1.25rem' }} />
      <Shimmer width="100%" height={`${height}px`} />
    </div>
  );
}

// ── Action feed item skeletons ──

interface FeedSkeletonProps {
  count?: number;
}

export function FeedSkeleton({ count = 4 }: FeedSkeletonProps) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
      {Array.from({ length: count }).map((_, i) => (
        <div
          key={i}
          style={{
            padding: '0.875rem 1rem',
            borderRadius: '0.75rem',
            border: '1px solid rgba(255,255,255,0.05)',
            backgroundColor: 'var(--pulse-surface)',
            display: 'flex',
            alignItems: 'center',
            gap: '1rem',
          }}
        >
          <Shimmer width="1rem" height="1rem" style={{ borderRadius: '50%', flexShrink: 0 }} />
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '0.375rem' }}>
            <Shimmer width="65%" height="0.875rem" />
            <Shimmer width="40%" height="0.75rem" />
          </div>
          <Shimmer width="3rem" height="1.25rem" />
        </div>
      ))}
    </div>
  );
}

// ── Full page loading skeleton ──

export default function LoadingSkeleton() {
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: '1.5rem',
        animation: 'fadeIn 0.5s ease-out',
      }}
    >
      {/* Fleet grid skeleton */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
          gap: '1rem',
        }}
      >
        {Array.from({ length: 4 }).map((_, i) => (
          <CardSkeleton key={i} />
        ))}
      </div>

      {/* Topology + Charts skeleton */}
      <div style={{ display: 'grid', gridTemplateColumns: '3fr 2fr', gap: '1rem' }}>
        <ChartSkeleton height={400} />
        <ChartSkeleton height={400} />
      </div>

      {/* Feed skeleton */}
      <FeedSkeleton count={5} />
    </div>
  );
}
