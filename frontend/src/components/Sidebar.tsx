'use client';

/**
 * Pulse Dashboard — Fixed Icon Sidebar Navigation
 *
 * 64px-wide fixed sidebar with icon buttons for the 4 dashboard sections.
 * Uses hash-based scroll navigation (#fleet, #topology, #charts, #actions)
 * so all sections live on a single-page layout.
 *
 * Features:
 *   - Active state detection via window.location.hash
 *   - Hover tooltip with section label (right-anchored)
 *   - Animated Pulse logo dot at the top
 *   - z-50 positioning above all content
 */

import { useEffect, useState } from 'react';
import { LayoutGrid, Network, BarChart3, ScrollText } from 'lucide-react';

interface NavItem {
  icon:    React.ReactNode;
  label:   string;
  href:    string;
  anchor:  string;        // hash fragment without #
}

const NAV_ITEMS: NavItem[] = [
  {
    icon:   <LayoutGrid size={22} />,
    label:  'Fleet',
    href:   '#fleet',
    anchor: 'fleet',
  },
  {
    icon:   <Network size={22} />,
    label:  'Topology',
    href:   '#topology',
    anchor: 'topology',
  },
  {
    icon:   <BarChart3 size={22} />,
    label:  'Charts',
    href:   '#charts',
    anchor: 'charts',
  },
  {
    icon:   <ScrollText size={22} />,
    label:  'Actions',
    href:   '#actions',
    anchor: 'actions',
  },
];

export default function Sidebar() {
  const [activeAnchor, setActiveAnchor] = useState('fleet');

  // Update active state when hash changes (browser back/forward + link clicks)
  useEffect(() => {
    const handleHashChange = () => {
      const hash = window.location.hash.replace('#', '');
      if (hash) setActiveAnchor(hash);
    };

    handleHashChange(); // Set initial state
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  return (
    <aside
      style={{
        position:        'fixed',
        left:            0,
        top:             0,
        width:           '64px',
        height:          '100vh',
        zIndex:          50,
        display:         'flex',
        flexDirection:   'column',
        alignItems:      'center',
        paddingTop:      '1rem',
        paddingBottom:   '1rem',
        backgroundColor: 'color-mix(in srgb, var(--pulse-surface) 90%, transparent)',
        backdropFilter:  'blur(12px)',
        WebkitBackdropFilter: 'blur(12px)',
        borderRight:     '1px solid rgba(255, 255, 255, 0.05)',
        boxShadow:       'var(--shadow-glass)',
      }}
    >
      {/* ── Logo ── */}
      <div
        style={{
          marginBottom: '2rem',
          display:      'flex',
          flexDirection: 'column',
          alignItems:   'center',
          gap:          '4px',
        }}
      >
        {/* Animated brand dot */}
        <div
          className="status-dot status-dot-danger"
          style={{ width: '14px', height: '14px' }}
        />
        <span
          style={{
            fontSize:   '9px',
            fontWeight: 700,
            letterSpacing: '0.15em',
            color:      'var(--pulse-primary)',
            textTransform: 'uppercase',
          }}
        >
          PULSE
        </span>
      </div>

      {/* ── Navigation Items ── */}
      <nav style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', flex: 1 }}>
        {NAV_ITEMS.map((item) => {
          const isActive = activeAnchor === item.anchor;

          return (
            <div
              key={item.anchor}
              style={{ position: 'relative' }}
              className="group"
            >
              <a
                href={item.href}
                onClick={() => setActiveAnchor(item.anchor)}
                style={{
                  display:        'flex',
                  alignItems:     'center',
                  justifyContent: 'center',
                  width:          '44px',
                  height:         '44px',
                  borderRadius:   '10px',
                  transition:     'all 0.2s ease',
                  color:   isActive ? 'var(--pulse-primary)' : 'var(--pulse-muted)',
                  backgroundColor: isActive
                    ? 'rgba(233, 69, 96, 0.12)'
                    : 'transparent',
                  border: isActive
                    ? '1px solid rgba(233, 69, 96, 0.25)'
                    : '1px solid transparent',
                  textDecoration: 'none',
                }}
                onMouseEnter={(e) => {
                  if (!isActive) {
                    (e.currentTarget as HTMLAnchorElement).style.color = 'var(--pulse-text)';
                    (e.currentTarget as HTMLAnchorElement).style.backgroundColor = 'rgba(255,255,255,0.05)';
                  }
                }}
                onMouseLeave={(e) => {
                  if (!isActive) {
                    (e.currentTarget as HTMLAnchorElement).style.color = 'var(--pulse-muted)';
                    (e.currentTarget as HTMLAnchorElement).style.backgroundColor = 'transparent';
                  }
                }}
                aria-label={item.label}
                title={item.label}
              >
                {item.icon}
              </a>

              {/* Hover tooltip — appears to the right of the sidebar */}
              <div
                style={{
                  position:       'absolute',
                  left:           '52px',
                  top:            '50%',
                  transform:      'translateY(-50%)',
                  backgroundColor: 'var(--pulse-overlay)',
                  color:          'var(--pulse-text)',
                  fontSize:       '12px',
                  fontWeight:     500,
                  padding:        '4px 10px',
                  borderRadius:   '6px',
                  whiteSpace:     'nowrap',
                  pointerEvents:  'none',
                  opacity:        0,
                  transition:     'opacity 0.15s ease',
                  border:         '1px solid rgba(255,255,255,0.08)',
                  boxShadow:      'var(--shadow-card)',
                  zIndex:         100,
                }}
                className="sidebar-tooltip"
              >
                {item.label}
              </div>
            </div>
          );
        })}
      </nav>

      {/* ── Bottom version badge ── */}
      <div
        style={{
          fontSize:      '9px',
          color:         'var(--pulse-muted)',
          letterSpacing: '0.05em',
          textAlign:     'center',
          marginTop:     'auto',
        }}
      >
        v1.0
      </div>

      {/* Tooltip hover CSS injected once */}
      <style>{`
        .group:hover .sidebar-tooltip { opacity: 1 !important; }
      `}</style>
    </aside>
  );
}
