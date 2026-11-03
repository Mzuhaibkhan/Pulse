'use client';

/**
 * Pulse Dashboard — Architectural Sidebar Navigation
 * Polite Chaos Aesthetic: Stark soot black, crisp bone hairline borders,
 * safety neon orange accents, and uppercase mono index labels.
 */

import { useEffect, useState } from 'react';
import { LayoutGrid, Network, BarChart3, ScrollText, Radio } from 'lucide-react';

interface NavItem {
  icon:    React.ReactNode;
  label:   string;
  index:   string;
  href:    string;
  anchor:  string;
}

const NAV_ITEMS: NavItem[] = [
  {
    icon:   <LayoutGrid size={20} />,
    label:  'Fleet Radar',
    index:  '01',
    href:   '#fleet',
    anchor: 'fleet',
  },
  {
    icon:   <Network size={20} />,
    label:  'Topology',
    index:  '02',
    href:   '#topology',
    anchor: 'topology',
  },
  {
    icon:   <BarChart3 size={20} />,
    label:  'Telemetry',
    index:  '03',
    href:   '#charts',
    anchor: 'charts',
  },
  {
    icon:   <ScrollText size={20} />,
    label:  'Audit Feed',
    index:  '04',
    href:   '#actions',
    anchor: 'actions',
  },
];

export default function Sidebar() {
  const [activeAnchor, setActiveAnchor] = useState('fleet');

  useEffect(() => {
    const handleHashChange = () => {
      const hash = window.location.hash.replace('#', '');
      if (hash) setActiveAnchor(hash);
    };

    handleHashChange();
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  return (
    <aside
      style={{
        position:        'fixed',
        left:            0,
        top:             0,
        width:           '68px',
        height:          '100vh',
        zIndex:          50,
        display:         'flex',
        flexDirection:   'column',
        alignItems:      'center',
        paddingTop:      '1.25rem',
        paddingBottom:   '1.25rem',
        backgroundColor: 'var(--pulse-surface)',
        borderRight:     '1px solid var(--pulse-border)',
        boxShadow:       '4px 0 24px rgba(0, 0, 0, 0.4)',
      }}
    >
      {/* ── Top Brand Emblem ── */}
      <a
        href="#"
        style={{
          textDecoration: 'none',
          marginBottom:   '2.25rem',
          display:        'flex',
          flexDirection:  'column',
          alignItems:     'center',
          gap:            '6px',
        }}
      >
        <div
          style={{
            width:           '32px',
            height:          '32px',
            borderRadius:    '8px',
            backgroundColor: 'rgba(255, 110, 20, 0.12)',
            border:          '1px solid rgba(255, 110, 20, 0.35)',
            display:         'flex',
            alignItems:      'center',
            justifyContent:  'center',
            color:           'var(--base-500)',
            transition:      'transform 0.4s ease',
          }}
          className="brand-emblem"
        >
          <Radio size={16} />
        </div>
        <span
          style={{
            fontFamily:    '"Big Shoulders Display", sans-serif',
            fontSize:      '14px',
            fontWeight:    900,
            letterSpacing: '0.05em',
            color:         'var(--base-100)',
            textTransform: 'uppercase',
          }}
        >
          Pulse
        </span>
      </a>

      {/* ── Navigation Items ── */}
      <nav style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', flex: 1, width: '100%', alignItems: 'center' }}>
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
                  flexDirection:  'column',
                  alignItems:     'center',
                  justifyContent: 'center',
                  width:          '44px',
                  height:         '44px',
                  borderRadius:   '10px',
                  transition:     'all 0.25s cubic-bezier(0.16, 1, 0.3, 1)',
                  color:          isActive ? 'var(--base-500)' : 'var(--base-300)',
                  backgroundColor: isActive ? 'rgba(255, 110, 20, 0.12)' : 'transparent',
                  border:         isActive ? '1px solid rgba(255, 110, 20, 0.4)' : '1px solid transparent',
                  textDecoration: 'none',
                }}
                onMouseEnter={(e) => {
                  if (!isActive) {
                    (e.currentTarget as HTMLAnchorElement).style.color = 'var(--base-100)';
                    (e.currentTarget as HTMLAnchorElement).style.backgroundColor = 'rgba(227, 227, 219, 0.05)';
                    (e.currentTarget as HTMLAnchorElement).style.borderColor = 'rgba(227, 227, 219, 0.15)';
                  }
                }}
                onMouseLeave={(e) => {
                  if (!isActive) {
                    (e.currentTarget as HTMLAnchorElement).style.color = 'var(--base-300)';
                    (e.currentTarget as HTMLAnchorElement).style.backgroundColor = 'transparent';
                    (e.currentTarget as HTMLAnchorElement).style.borderColor = 'transparent';
                  }
                }}
                aria-label={item.label}
              >
                {item.icon}
              </a>

              {/* Polite Chaos Editorial Hover Tooltip */}
              <div
                style={{
                  position:        'absolute',
                  left:            '56px',
                  top:             '50%',
                  transform:       'translateY(-50%)',
                  backgroundColor: 'var(--pulse-surface)',
                  color:           'var(--base-100)',
                  fontFamily:      '"Geist Mono", monospace',
                  fontSize:        '11px',
                  fontWeight:      600,
                  letterSpacing:   '0.06em',
                  textTransform:   'uppercase',
                  padding:         '6px 12px',
                  borderRadius:    '6px',
                  whiteSpace:      'nowrap',
                  pointerEvents:   'none',
                  opacity:         0,
                  transition:      'opacity 0.15s ease, transform 0.15s ease',
                  border:          '1px solid var(--pulse-border)',
                  boxShadow:       '0 8px 24px rgba(0, 0, 0, 0.6)',
                  zIndex:          100,
                  display:         'flex',
                  alignItems:      'center',
                  gap:             '8px',
                }}
                className="sidebar-tooltip"
              >
                <span style={{ color: 'var(--base-500)' }}>{item.index}</span>
                <span>{item.label}</span>
              </div>
            </div>
          );
        })}
      </nav>

      {/* ── System Status Footer ── */}
      <div
        style={{
          display:        'flex',
          flexDirection:  'column',
          alignItems:     'center',
          gap:            '4px',
          marginTop:      'auto',
        }}
      >
        <span
          style={{
            fontFamily:    '"Geist Mono", monospace',
            fontSize:      '10px',
            color:         'var(--base-300)',
            letterSpacing: '0.08em',
          }}
        >
          SYS.101
        </span>
        <div
          style={{
            width:           '6px',
            height:          '6px',
            borderRadius:    '50%',
            backgroundColor: 'var(--base-500)',
            boxShadow:       '0 0 8px rgba(255, 110, 20, 0.6)',
          }}
        />
      </div>

      <style>{`
        .group:hover .sidebar-tooltip {
          opacity: 1 !important;
          transform: translateY(-50%) translateX(4px) !important;
        }
        .brand-emblem:hover {
          transform: rotate(180deg);
        }
      `}</style>
    </aside>
  );
}
