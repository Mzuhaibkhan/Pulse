'use client';

/**
 * Pulse Dashboard — Empty State Component
 *
 * Centered illustration with an icon, title, and description line.
 * Renders when there is no data to show — no pipelines registered,
 * no actions in the feed, no containers in a pipeline.
 *
 * Used in:
 *   FleetOverview  — "No pipelines registered yet"
 *   ActionFeed     — "No actions recorded yet"
 *   TopologyGraph  — "No topology data"
 */

interface EmptyStateProps {
  /** Lucide icon element, e.g. <Server size={40} /> */
  icon:        React.ReactNode;
  /** Short, bold title */
  title:       string;
  /** Longer description / call-to-action */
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
        animation:      'fadeIn 0.5s ease-out',
      }}
    >
      {/* Icon container with subtle glass ring */}
      <div
        style={{
          display:         'flex',
          alignItems:      'center',
          justifyContent:  'center',
          width:           '80px',
          height:          '80px',
          borderRadius:    '50%',
          backgroundColor: 'rgba(255, 255, 255, 0.03)',
          border:          '1px solid rgba(255, 255, 255, 0.08)',
          color:           'var(--pulse-muted)',
          marginBottom:    '0.5rem',
        }}
      >
        {icon}
      </div>

      {/* Title */}
      <h3
        style={{
          fontSize:   '1rem',
          fontWeight: 600,
          color:      'var(--pulse-subtext)',
          margin:     0,
        }}
      >
        {title}
      </h3>

      {/* Description */}
      <p
        style={{
          fontSize:  '0.875rem',
          color:     'var(--pulse-muted)',
          maxWidth:  '320px',
          lineHeight: 1.5,
          margin:    0,
        }}
      >
        {description}
      </p>
    </div>
  );
}
