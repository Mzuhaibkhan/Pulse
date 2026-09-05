'use client';

// ══════════════════════════════════════════════════════════════
// EmptyState — Centered illustration for empty data states
// ══════════════════════════════════════════════════════════════

interface EmptyStateProps {
  icon: React.ReactNode;
  title: string;
  description?: string;
}

export default function EmptyState({ icon, title, description }: EmptyStateProps) {
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '4rem 2rem',
        gap: '0.875rem',
        animation: 'fadeIn 0.5s ease-out',
      }}
    >
      <div
        style={{
          width: '4rem',
          height: '4rem',
          borderRadius: '1rem',
          backgroundColor: 'rgba(255,255,255,0.04)',
          border: '1px solid rgba(255,255,255,0.08)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: 'var(--pulse-muted)',
        }}
      >
        {icon}
      </div>
      <h3
        style={{
          fontSize: '1rem',
          fontWeight: 600,
          color: 'var(--pulse-subtext)',
          margin: 0,
        }}
      >
        {title}
      </h3>
      {description && (
        <p
          style={{
            fontSize: '0.875rem',
            color: 'var(--pulse-muted)',
            margin: 0,
            textAlign: 'center',
            maxWidth: '24rem',
          }}
        >
          {description}
        </p>
      )}
    </div>
  );
}
