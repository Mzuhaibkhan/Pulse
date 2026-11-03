/**
 * Pulse Dashboard — Page-level Loading State
 * Polite Chaos Aesthetic: Monochromatic soot skeleton blocks.
 */

import {
  CardSkeleton,
  ChartSkeleton,
  FeedSkeleton,
}                   from '@/components/LoadingSkeleton';

export default function Loading() {
  return (
    <div
      style={{
        display:       'flex',
        flexDirection: 'column',
        gap:           '2.5rem',
        animation:     'fadeIn 0.4s ease-out',
        padding:       '0.5rem',
      }}
    >
      {/* Fleet Overview skeleton */}
      <CardSkeleton />

      {/* Topology + Charts grid skeleton */}
      <div
        style={{
          display:             'grid',
          gridTemplateColumns: 'minmax(0, 1.4fr) minmax(0, 1fr)',
          gap:                 '1.5rem',
        }}
      >
        <ChartSkeleton />
        <ChartSkeleton />
      </div>

      {/* Action Feed skeleton */}
      <FeedSkeleton />
    </div>
  );
}
