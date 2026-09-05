// ══════════════════════════════════════════════════════════════
// Pulse Dashboard — Utility Functions
// Formatting helpers and fleet health aggregation logic
// ══════════════════════════════════════════════════════════════

import { HealthState, ContainerState } from './types';
import { formatDistanceToNow, format } from 'date-fns';

// ── Fleet Health Aggregation ──

/**
 * Compute the aggregate health for a pipeline based on its containers.
 *
 * Strategy: "worst-state-wins"
 * - If ANY container is IMPENDING_CRASH → pipeline is red
 * - If ANY container is TRANSIENT_SPIKE (but none crashed) → pipeline is amber
 * - If ALL containers are HEALTHY → pipeline is green
 */
export function aggregateHealth(containers: Map<string, ContainerState>): HealthState {
  let worst = HealthState.HEALTHY;
  for (const container of containers.values()) {
    if (container.health > worst) {
      worst = container.health;
    }
    // Short-circuit: can't get worse than IMPENDING_CRASH
    if (worst === HealthState.IMPENDING_CRASH) break;
  }
  return worst;
}

// ── Metric Formatters ──

/**
 * Format a percentage value for display.
 * @example formatPercent(72.4) → "72.4%"
 */
export function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`;
}

/**
 * Format megabytes for display, converting to GB when appropriate.
 * @example formatMB(1536) → "1.5 GB"
 * @example formatMB(256)  → "256 MB"
 */
export function formatMB(value: number): string {
  if (value >= 1024) return `${(value / 1024).toFixed(1)} GB`;
  return `${value.toFixed(0)} MB`;
}

/**
 * Format raw bytes adaptively: B → KB → MB → GB.
 * @example formatBytes(1073741824) → "1.0 GB"
 * @example formatBytes(1048576)    → "1.0 MB"
 * @example formatBytes(1024)       → "1.0 KB"
 * @example formatBytes(512)        → "512 B"
 */
export function formatBytes(bytes: number): string {
  if (bytes >= 1_073_741_824) return `${(bytes / 1_073_741_824).toFixed(1)} GB`;
  if (bytes >= 1_048_576)     return `${(bytes / 1_048_576).toFixed(1)} MB`;
  if (bytes >= 1_024)         return `${(bytes / 1_024).toFixed(1)} KB`;
  return `${bytes} B`;
}

// ── Timestamp Formatters ──

/**
 * Format an ISO timestamp as HH:mm:ss for chart axes and action cards.
 * @example formatTimestamp("2026-09-05T14:30:05.123Z") → "14:30:05"
 */
export function formatTimestamp(iso: string): string {
  try {
    return format(new Date(iso), 'HH:mm:ss');
  } catch {
    return iso;
  }
}

/**
 * Format an ISO timestamp as a human-readable relative time.
 * @example formatTimeAgo("2026-09-05T14:30:00Z") → "3 seconds ago"
 */
export function formatTimeAgo(iso: string): string {
  try {
    return formatDistanceToNow(new Date(iso), { addSuffix: true });
  } catch {
    return iso;
  }
}

// ── Container ID Helpers ──

/**
 * Truncate a Docker container ID to the first 12 characters (standard short form).
 * @example shortId("abc123def456789...") → "abc123def456"
 */
export function shortId(id: string): string {
  return id.substring(0, 12);
}

// ── Health Count Helpers ──

/**
 * Count containers by health state across a collection.
 */
export function countHealthStates(containers: Map<string, ContainerState>): {
  healthy: number;
  transient: number;
  danger: number;
} {
  let healthy = 0;
  let transient = 0;
  let danger = 0;

  for (const c of containers.values()) {
    if (c.health === HealthState.HEALTHY)         healthy++;
    else if (c.health === HealthState.TRANSIENT_SPIKE) transient++;
    else if (c.health === HealthState.IMPENDING_CRASH) danger++;
  }

  return { healthy, transient, danger };
}

// ── CSS Class Helpers ──

/**
 * Conditionally join CSS class strings (lightweight clsx alternative).
 */
export function cx(...classes: (string | boolean | undefined | null)[]): string {
  return classes.filter(Boolean).join(' ');
}
