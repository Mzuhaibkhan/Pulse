'use client';

/**
 * Pulse Dashboard — Error Boundary
 * Polite Chaos Aesthetic: Stark editorial framing and tactical retry trigger.
 */

import { RotateCcw } from 'lucide-react';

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
        gap:            '1.25rem',
        textAlign:      'center',
        padding:        '3rem 2rem',
        animation:      'fadeIn 0.4s ease-out',
      }}
    >
      {/* Alert mark */}
      <span
        style={{
          fontFamily:    '"Big Shoulders Display", sans-serif',
          fontSize:      '4.5rem',
          fontWeight:    900,
          color:         'var(--base-500)',
          lineHeight:    1,
        }}
      >
        !FAULT
      </span>

      {/* Title */}
      <h2
        style={{
          fontFamily:    '"Big Shoulders Display", sans-serif',
          fontSize:      '1.75rem',
          fontWeight:    900,
          color:         'var(--base-100)',
          textTransform: 'uppercase',
          letterSpacing: '-0.02em',
          margin:        0,
        }}
      >
        ANOMALOUS DASHBOARD STATE DETECTED
      </h2>

      {/* Error message */}
      <p
        style={{
          fontFamily:  '"Geist Mono", monospace',
          fontSize:    '12px',
          color:       'var(--base-300)',
          maxWidth:    '480px',
          lineHeight:  1.5,
          margin:      0,
        }}
      >
        {error.message || 'An unexpected runtime fault interrupted telemetry execution.'}
      </p>

      {/* Digest */}
      {error.digest && (
        <code
          style={{
            fontSize:        '10px',
            color:           'var(--base-300)',
            backgroundColor: 'rgba(227, 227, 219, 0.05)',
            border:          '1px solid var(--pulse-border)',
            padding:         '3px 8px',
            borderRadius:    '4px',
            fontFamily:      '"Geist Mono", monospace',
          }}
        >
          TRACE_DIGEST // {error.digest}
        </code>
      )}

      {/* Retry button */}
      <button
        onClick={reset}
        className="pc-button"
        style={{ marginTop: '0.75rem' }}
      >
        <span className="pc-button-icon">
          <RotateCcw size={10} />
        </span>
        <span>REINITIALIZE DASHBOARD</span>
      </button>
    </div>
  );
}
