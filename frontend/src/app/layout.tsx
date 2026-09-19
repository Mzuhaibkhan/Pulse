import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'Pulse — Self-Healing DevOps Engine',
  description: 'Real-time container health monitoring and autonomous remediation dashboard',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500&display=swap"
          rel="stylesheet"
        />
      </head>
      <body
        style={{
          display: 'flex',
          minHeight: '100vh',
          backgroundColor: 'var(--pulse-base)',
          color: 'var(--pulse-text)',
          fontFamily: 'var(--font-sans)',
          WebkitFontSmoothing: 'antialiased',
        }}
      >
        {/*
          Sidebar and Header are rendered inside page.tsx (client component)
          because they require WebSocket state from the Zustand store.
          This root layout stays as a Server Component for optimal performance.

          Layout structure:
          ┌────┬──────────────────────────────────────────┐
          │    │              <Header>                    │
          │ S  ├──────────────────────────────────────────┤
          │ i  │                                          │
          │ d  │              <main>                      │
          │ e  │              {children}                  │
          │ b  │                                          │
          │ a  │                                          │
          │ r  │                                          │
          └────┴──────────────────────────────────────────┘
        */}
        {children}
      </body>
    </html>
  );
}
