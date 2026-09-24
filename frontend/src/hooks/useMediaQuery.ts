'use client';

/**
 * Pulse Dashboard — Responsive Breakpoint Hook
 *
 * SSR-safe wrapper around window.matchMedia() that:
 *   - Initialises with `false` (avoids hydration mismatch)
 *   - Updates reactively via MediaQueryList change events
 *   - Cleans up listeners on unmount
 *
 * Usage:
 *   const isMobile  = useMediaQuery('(max-width: 768px)');
 *   const isTablet  = useMediaQuery('(max-width: 1024px)');
 *   const isCompact = useMediaQuery('(max-height: 800px)');
 *
 * Common use cases in Pulse:
 *   - Collapse sidebar icon-only on mobile
 *   - Stack topology + charts vertically on tablet
 *   - Adjust chart heights on small screens
 */

import { useState, useEffect } from 'react';

export function useMediaQuery(query: string): boolean {
  // Always start false — avoids SSR / client hydration mismatch.
  // The real value is set in the useEffect after first client render.
  const [matches, setMatches] = useState(false);

  useEffect(() => {
    const mediaQuery = window.matchMedia(query);

    // Set the correct initial value immediately after mount
    setMatches(mediaQuery.matches);

    // Subscribe to changes (e.g. resizing window, rotating device)
    const handler = (event: MediaQueryListEvent) => setMatches(event.matches);
    mediaQuery.addEventListener('change', handler);

    // Cleanup: remove listener when component unmounts or query changes
    return () => mediaQuery.removeEventListener('change', handler);
  }, [query]);

  return matches;
}
