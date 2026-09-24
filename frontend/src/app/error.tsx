'use client';

/**
 * Pulse Dashboard — Error Boundary
 *
 * Next.js App Router error.tsx: automatically wraps each route segment.
 * Catches unhandled runtime errors thrown by client components.
 *
 * Props (provided by Next.js):
 *   error — the thrown Error, with optional .digest for server-side correlation
 *   reset — function to retry rendering the route segment
 */

export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div
      style={{
        display:        'flex',
        flexDirection:  'column',
        alignItems:     'center',
        justifyContent: 'center',
        minHeight:      '50vh',
        gap:            '1rem',
        textAlign:      'center',
        padding:        '2rem',
        animation:      'fadeIn 0.4s ease-out',
      }}
    >
      {/* Warning icon */}
      <div style={{ fontSize: '3.5rem', lineHeight: 1 }}>⚠️</div>

      {/* Title */}
      <h2
        style={{
          fontSize:   '1.25rem',
          fontWeight: 700,
          color:      'var(--pulse-text)',
          margin:     0,
        }}
      >
        Something went wrong
      </h2>

      {/* Error message */}
      <p
        style={{
          fontSize:  '0.875rem',
          color:     'var(--pulse-subtext)',
          maxWidth:  '440px',
          lineHeight: 1.6,
          margin:    0,
          fontFamily: 'var(--font-mono)',
        }}
      >
        {error.message || 'An unexpected error occurred in the dashboard.'}
      </p>

      {/* Digest (server-side correlation ID for debugging) */}
      {error.digest && (
        <code
          style={{
            fontSize:        '11px',
            color:           'var(--pulse-muted)',
            backgroundColor: 'rgba(255,255,255,0.04)',
            padding:         '3px 8px',
            borderRadius:    '4px',
          }}
        >
          digest: {error.digest}
        </code>
      )}

      {/* Retry button */}
      <button
        onClick={reset}
        style={{
          padding:         '8px 24px',
          backgroundColor: 'var(--pulse-primary)',
          color:           '#fff',
          border:          'none',
          borderRadius:    '8px',
          fontSize:        '14px',
          fontWeight:      600,
          cursor:          'pointer',
          marginTop:       '0.5rem',
          transition:      'opacity 0.15s ease',
        }}
        onMouseEnter={(e) => ((e.currentTarget as HTMLButtonElement).style.opacity = '0.85')}
        onMouseLeave={(e) => ((e.currentTarget as HTMLButtonElement).style.opacity = '1')}
      >
        Try Again
      </button>
    </div>
  );
}
