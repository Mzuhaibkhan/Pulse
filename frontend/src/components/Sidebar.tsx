'use client';

// ══════════════════════════════════════════════════════════════
// Sidebar — Fixed icon sidebar with navigation items
// ══════════════════════════════════════════════════════════════

import { usePathname } from 'next/navigation';
import Link from 'next/link';
import { LayoutGrid, Network, BarChart3, ScrollText } from 'lucide-react';

const NAV_ITEMS = [
  { icon: LayoutGrid, label: 'Fleet',    href: '/#fleet',    id: 'nav-fleet' },
  { icon: Network,    label: 'Topology', href: '/#topology', id: 'nav-topology' },
  { icon: BarChart3,  label: 'Charts',   href: '/#charts',   id: 'nav-charts' },
  { icon: ScrollText, label: 'Actions',  href: '/#actions',  id: 'nav-actions' },
];

export default function Sidebar() {
  const pathname = usePathname();

  return (
    <nav
      id="sidebar"
      style={{
        position: 'fixed',
        left: 0,
        top: 0,
        height: '100vh',
        width: '4rem',          /* 64px */
        zIndex: 50,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        paddingTop: '1rem',
        paddingBottom: '1rem',
        gap: '0.5rem',
        background: 'color-mix(in srgb, var(--pulse-surface) 80%, transparent)',
        backdropFilter: 'blur(12px)',
        WebkitBackdropFilter: 'blur(12px)',
        borderRight: '1px solid rgba(255,255,255,0.05)',
        boxShadow: '0 8px 32px 0 rgba(0,0,0,0.37)',
      }}
    >
      {/* Logo / Brand mark */}
      <div
        style={{
          marginBottom: '1.5rem',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          position: 'relative',
        }}
      >
        <div
          style={{
            width: '2rem',
            height: '2rem',
            borderRadius: '0.5rem',
            backgroundColor: 'var(--pulse-primary)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            animation: 'pulseGlow 2s ease-in-out infinite',
            fontWeight: 700,
            fontSize: '1rem',
            color: 'white',
          }}
        >
          P
        </div>
      </div>

      {/* Navigation items */}
      {NAV_ITEMS.map(({ icon: Icon, label, href, id }) => {
        const isActive = pathname === '/' && href.startsWith('/#');
        return (
          <Link
            key={id}
            id={id}
            href={href}
            title={label}
            style={{
              position: 'relative',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '2.5rem',
              height: '2.5rem',
              borderRadius: '0.5rem',
              color: isActive ? 'var(--pulse-primary)' : 'var(--pulse-muted)',
              backgroundColor: isActive ? 'rgba(233,69,96,0.1)' : 'transparent',
              transition: 'all 0.2s ease',
              textDecoration: 'none',
            }}
            onMouseEnter={(e) => {
              const el = e.currentTarget as HTMLElement;
              el.style.color = 'var(--pulse-text)';
              el.style.backgroundColor = 'rgba(255,255,255,0.05)';
              const tooltip = el.querySelector('[data-tooltip]') as HTMLElement;
              if (tooltip) tooltip.style.opacity = '1';
            }}
            onMouseLeave={(e) => {
              const el = e.currentTarget as HTMLElement;
              el.style.color = isActive ? 'var(--pulse-primary)' : 'var(--pulse-muted)';
              el.style.backgroundColor = isActive ? 'rgba(233,69,96,0.1)' : 'transparent';
              const tooltip = el.querySelector('[data-tooltip]') as HTMLElement;
              if (tooltip) tooltip.style.opacity = '0';
            }}
          >
            <Icon size={20} strokeWidth={1.5} />

            {/* Tooltip */}
            <div
              data-tooltip
              style={{
                position: 'absolute',
                left: '3.5rem',
                backgroundColor: 'var(--pulse-overlay)',
                color: 'var(--pulse-text)',
                padding: '0.25rem 0.625rem',
                borderRadius: '0.375rem',
                fontSize: '0.75rem',
                fontWeight: 500,
                whiteSpace: 'nowrap',
                opacity: 0,
                transition: 'opacity 0.15s ease',
                pointerEvents: 'none',
                border: '1px solid rgba(255,255,255,0.1)',
              }}
            >
              {label}
            </div>
          </Link>
        );
      })}
    </nav>
  );
}
