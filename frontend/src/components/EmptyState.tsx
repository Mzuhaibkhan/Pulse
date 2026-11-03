'use client';

/**
 * Pulse Dashboard — Empty State Component
 * Polite Chaos Aesthetic: Stark architectural framing, muted taupe tones,
 * and high-contrast uppercase typography.
 */

interface EmptyStateProps {
  icon:        React.ReactNode;
  title:       string;
  description: string;
}

export default function EmptyState({ icon, title, description }: EmptyStateProps) {
  return (
    <div
      style={{
        display:        'flex',
        flexDirection:  'column',
        alignItems:     'center',
        justifyContent: 'center',
        padding:        '4rem 2rem',
        textAlign:      'center',
        gap:            '1rem',
        animation:      'fadeIn 0.4s ease-out',
      }}
    >
      {/* Icon ring */}
      <div
        style={{
          display:         'flex',
          alignItems:      'center',
          justifyContent:  'center',
          width:           '72px',
          height:          '72px',
          borderRadius:    '50%',
          backgroundColor: 'rgba(227, 227, 219, 0.03)',
          border:          '1px solid var(--pulse-border)',
          color:           'var(--base-300)',
          marginBottom:    '0.5rem',
        }}
      >
        {icon}
      </div>

      {/* Title */}
      <h3
        style={{
          fontFamily:    '"Big Shoulders Display", sans-serif',
          fontSize:      '1.35rem',
          fontWeight:    900,
          color:         'var(--base-100)',
          textTransform: 'uppercase',
          letterSpacing: '-0.02em',
          margin:        0,
        }}
      >
        {title}
      </h3>

      {/* Description */}
      <p
        style={{
          fontFamily:  '"PP Neue Montreal", sans-serif',
          fontSize:    '0.9rem',
          color:       'var(--base-300)',
          maxWidth:    '340px',
          lineHeight:  1.4,
          margin:      0,
        }}
      >
        {description}
      </p>
    </div>
  );
}
