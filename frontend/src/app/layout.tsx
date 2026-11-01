import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'Pulse — Autonomous Self-Healing Fleet Engine',
  description: 'Real-time telemetry, predictive ML classification, and autonomous remediation',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <body
        style={{
          display: 'flex',
          minHeight: '100vh',
          backgroundColor: 'var(--pulse-base)',
          color: 'var(--pulse-text)',
          fontFamily: "'PP Neue Montreal', -apple-system, sans-serif",
          WebkitFontSmoothing: 'antialiased',
        }}
      >
        {children}
      </body>
    </html>
  );
}
