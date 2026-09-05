'use client';

/**
 * Phase 1 verification page — demonstrates the Pulse design system.
 * This will be replaced in Phase 4 with the full dashboard.
 */
export default function Home() {
  return (
    <div
      style={{
        padding: '2rem',
        minHeight: '100vh',
        backgroundColor: 'var(--pulse-base)',
        color: 'var(--pulse-text)',
        fontFamily: 'Inter, system-ui, sans-serif',
      }}
    >
      {/* Header */}
      <div style={{ marginBottom: '2rem' }}>
        <h1
          style={{
            fontSize: '2rem',
            fontWeight: 700,
            color: 'var(--pulse-text)',
            display: 'flex',
            alignItems: 'center',
            gap: '0.75rem',
          }}
        >
          <span
            className="status-dot status-dot-danger"
            style={{ width: '1rem', height: '1rem' }}
          />
          Pulse — DevOps Engine
        </h1>
        <p style={{ color: 'var(--pulse-subtext)', marginTop: '0.25rem' }}>
          Phase 1: Design System Verification
        </p>
      </div>

      {/* Color Palette */}
      <section style={{ marginBottom: '2rem' }}>
        <h2
          style={{
            fontSize: '1rem',
            fontWeight: 600,
            color: 'var(--pulse-subtext)',
            textTransform: 'uppercase',
            letterSpacing: '0.1em',
            marginBottom: '1rem',
          }}
        >
          Color Palette
        </h2>
        <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap' }}>
          {[
            { name: 'Base', color: 'var(--pulse-base)', border: true },
            { name: 'Surface', color: 'var(--pulse-surface)' },
            { name: 'Overlay', color: 'var(--pulse-overlay)' },
            { name: 'Primary', color: 'var(--pulse-primary)' },
            { name: 'Healthy', color: 'var(--pulse-healthy)' },
            { name: 'Transient', color: 'var(--pulse-transient)' },
            { name: 'Danger', color: 'var(--pulse-danger)' },
            { name: 'Blue', color: 'var(--pulse-blue)' },
            { name: 'Lavender', color: 'var(--pulse-lavender)' },
          ].map(({ name, color, border }) => (
            <div key={name} style={{ textAlign: 'center' }}>
              <div
                style={{
                  width: '4rem',
                  height: '4rem',
                  borderRadius: '0.5rem',
                  backgroundColor: color,
                  border: border ? '1px solid rgba(255,255,255,0.2)' : 'none',
                  marginBottom: '0.25rem',
                }}
              />
              <span style={{ fontSize: '0.7rem', color: 'var(--pulse-muted)' }}>{name}</span>
            </div>
          ))}
        </div>
      </section>

      {/* Glass Cards */}
      <section style={{ marginBottom: '2rem' }}>
        <h2
          style={{
            fontSize: '1rem',
            fontWeight: 600,
            color: 'var(--pulse-subtext)',
            textTransform: 'uppercase',
            letterSpacing: '0.1em',
            marginBottom: '1rem',
          }}
        >
          Glassmorphism Cards
        </h2>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '1rem' }}>
          {/* Healthy Pipeline */}
          <div className="pipeline-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
              <div>
                <h3 style={{ fontWeight: 600, color: 'var(--pulse-text)', marginBottom: '0.25rem' }}>
                  prod-pipeline-01
                </h3>
                <span className="env-tag env-tag-production">production</span>
              </div>
              <span className="status-dot status-dot-healthy" />
            </div>
            <p style={{ fontSize: '0.875rem', color: 'var(--pulse-subtext)', marginTop: '0.75rem' }}>
              4 containers · 🟢 All healthy
            </p>
            <div style={{ marginTop: '0.75rem' }}>
              <div
                style={{
                  fontFamily: 'JetBrains Mono, monospace',
                  fontSize: '1.5rem',
                  fontWeight: 700,
                  color: 'var(--pulse-healthy)',
                }}
              >
                72.4%
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--pulse-muted)' }}>avg CPU</div>
            </div>
          </div>

          {/* Transient Pipeline */}
          <div className="pipeline-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
              <div>
                <h3 style={{ fontWeight: 600, color: 'var(--pulse-text)', marginBottom: '0.25rem' }}>
                  staging-api-v2
                </h3>
                <span className="env-tag env-tag-staging">staging</span>
              </div>
              <span className="status-dot status-dot-transient" />
            </div>
            <p style={{ fontSize: '0.875rem', color: 'var(--pulse-subtext)', marginTop: '0.75rem' }}>
              2 containers · 🟡 1 transient spike
            </p>
            <div style={{ marginTop: '0.75rem' }}>
              <div
                style={{
                  fontFamily: 'JetBrains Mono, monospace',
                  fontSize: '1.5rem',
                  fontWeight: 700,
                  color: 'var(--pulse-transient)',
                }}
              >
                89.1%
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--pulse-muted)' }}>avg CPU</div>
            </div>
          </div>

          {/* Danger Pipeline */}
          <div className="pipeline-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
              <div>
                <h3 style={{ fontWeight: 600, color: 'var(--pulse-text)', marginBottom: '0.25rem' }}>
                  dev-local-debug
                </h3>
                <span className="env-tag env-tag-development">development</span>
              </div>
              <span className="status-dot status-dot-danger" />
            </div>
            <p style={{ fontSize: '0.875rem', color: 'var(--pulse-subtext)', marginTop: '0.75rem' }}>
              3 containers · 🔴 Impending crash
            </p>
            <div style={{ marginTop: '0.75rem' }}>
              <div
                style={{
                  fontFamily: 'JetBrains Mono, monospace',
                  fontSize: '1.5rem',
                  fontWeight: 700,
                  color: 'var(--pulse-danger)',
                }}
              >
                97.8%
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--pulse-muted)' }}>avg CPU</div>
            </div>
          </div>
        </div>
      </section>

      {/* Status Dots & Animations */}
      <section style={{ marginBottom: '2rem' }}>
        <h2
          style={{
            fontSize: '1rem',
            fontWeight: 600,
            color: 'var(--pulse-subtext)',
            textTransform: 'uppercase',
            letterSpacing: '0.1em',
            marginBottom: '1rem',
          }}
        >
          Status Indicators
        </h2>
        <div className="glass-card" style={{ padding: '1.5rem' }}>
          <div style={{ display: 'flex', gap: '2rem', alignItems: 'center' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span className="status-dot status-dot-healthy" />
              <span style={{ fontSize: '0.875rem', color: 'var(--pulse-healthy)' }}>Healthy</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span className="status-dot status-dot-transient" />
              <span style={{ fontSize: '0.875rem', color: 'var(--pulse-transient)' }}>
                Transient Spike (blinking)
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span className="status-dot status-dot-danger" />
              <span style={{ fontSize: '0.875rem', color: 'var(--pulse-danger)' }}>
                Impending Crash (glowing)
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Loading Skeleton */}
      <section style={{ marginBottom: '2rem' }}>
        <h2
          style={{
            fontSize: '1rem',
            fontWeight: 600,
            color: 'var(--pulse-subtext)',
            textTransform: 'uppercase',
            letterSpacing: '0.1em',
            marginBottom: '1rem',
          }}
        >
          Loading Skeleton
        </h2>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '1rem' }}>
          {[0, 1, 2].map((i) => (
            <div key={i} style={{ padding: '1.25rem', borderRadius: '0.75rem', border: '1px solid rgba(255,255,255,0.05)' }}>
              <div className="skeleton" style={{ height: '1.25rem', width: '60%', marginBottom: '0.75rem' }} />
              <div className="skeleton" style={{ height: '0.875rem', width: '40%', marginBottom: '1rem' }} />
              <div className="skeleton" style={{ height: '2rem', width: '50%' }} />
            </div>
          ))}
        </div>
      </section>

      {/* Typography */}
      <section>
        <h2
          style={{
            fontSize: '1rem',
            fontWeight: 600,
            color: 'var(--pulse-subtext)',
            textTransform: 'uppercase',
            letterSpacing: '0.1em',
            marginBottom: '1rem',
          }}
        >
          Typography
        </h2>
        <div className="glass-card" style={{ padding: '1.5rem' }}>
          <p style={{ fontSize: '0.875rem', color: 'var(--pulse-text)', marginBottom: '0.5rem' }}>
            Body text — Inter font (primary text color)
          </p>
          <p style={{ fontSize: '0.875rem', color: 'var(--pulse-subtext)', marginBottom: '0.5rem' }}>
            Secondary text — Inter font (subtext color)
          </p>
          <p style={{ fontSize: '0.875rem', color: 'var(--pulse-muted)' }}>
            Muted text — Inter font (disabled/inactive)
          </p>
          <p
            style={{
              fontFamily: 'JetBrains Mono, monospace',
              fontSize: '0.875rem',
              color: 'var(--pulse-blue)',
              marginTop: '0.75rem',
            }}
          >
            abc123def456  ←  JetBrains Mono (container IDs, metrics)
          </p>
        </div>
      </section>
    </div>
  );
}
