/**
 * Pulse Dashboard — Page-level Loading State
 *
 * Automatically shown by Next.js App Router while the page suspends.
 * Renders shimmer skeletons matching the shape of the main dashboard layout:
 *   - Fleet Overview: 4 shimmer cards in a responsive grid
 *   - Topology + Charts: two side-by-side shimmer blocks
 *   - Action Feed: 5 shimmer feed rows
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
        gap:           '2rem',
        animation:     'fadeIn 0.5s ease-out',
        padding:       '0.25rem',
      }}
    >
      {/* Fleet Overview skeleton */}
      <CardSkeleton />

      {/* Topology + Charts grid skeleton */}
      <div
        style={{
          display:             'grid',
          gridTemplateColumns: '3fr 2fr',
          gap:                 '1rem',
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
