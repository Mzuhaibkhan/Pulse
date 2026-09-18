/**
 * Pulse Dashboard — Utility Functions
 *
 * Pure helper functions for formatting, aggregation, and class merging.
 * No side effects, no React imports — safe to use in any context.
 */

import { format, formatDistanceToNow, parseISO } from 'date-fns';
import { clsx, type ClassValue } from 'clsx';
import { HealthState, type ContainerState } from './types';

// ── Class Merging ────────────────────────────────────────────────────────────

/**
 * Merge Tailwind class strings conditionally.
 * Thin wrapper around `clsx` — import this instead of clsx directly
 * so we can add tailwind-merge later without changing call sites.
 */
export function cn(...inputs: ClassValue[]): string {
  return clsx(inputs);
}

// ── Fleet Health Aggregation ─────────────────────────────────────────────────

/**
 * Aggregate the overall health of a pipeline from its containers.
 *
 * Strategy: "worst state wins"
 *   - If ANY container is IMPENDING_CRASH → pipeline is IMPENDING_CRASH
 *   - Else if ANY container is TRANSIENT_SPIKE → pipeline is TRANSIENT_SPIKE
 *   - Else → HEALTHY
 *
 * This ensures a single crashing container surfaces immediately at the
 * pipeline level — operators never miss a critical event.
 */
export function aggregateHealth(
  containers: Map<string, ContainerState>,
): HealthState {
  let worst: HealthState = HealthState.HEALTHY;

  for (const container of containers.values()) {
    if (container.health === HealthState.IMPENDING_CRASH) {
      return HealthState.IMPENDING_CRASH; // Short-circuit — can't get worse
    }
    if (container.health === HealthState.TRANSIENT_SPIKE) {
      worst = HealthState.TRANSIENT_SPIKE;
    }
  }

  return worst;
}

// ── Number Formatting ────────────────────────────────────────────────────────

/**
 * Format a float as a percentage string.
 * @example formatPercent(72.4) → "72.4%"
 * @example formatPercent(100)  → "100.0%"
 */
export function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`;
}

/**
 * Format megabytes with adaptive unit selection.
 * @example formatMB(256)  → "256 MB"
 * @example formatMB(1536) → "1.5 GB"
 * @example formatMB(0.5)  → "512 KB"
 */
export function formatMB(value: number): string {
  if (value >= 1024) {
    return `${(value / 1024).toFixed(1)} GB`;
  }
  if (value < 1) {
    return `${(value * 1024).toFixed(0)} KB`;
  }
  return `${value.toFixed(0)} MB`;
}

/**
 * Format raw byte count with adaptive unit selection.
 * @example formatBytes(512)          → "512 B"
 * @example formatBytes(15000)        → "14.6 KB"
 * @example formatBytes(2_000_000)    → "1.9 MB"
 * @example formatBytes(3_000_000_000)→ "2.8 GB"
 */
export function formatBytes(bytes: number): string {
  if (bytes < 1_024) {
    return `${bytes} B`;
  }
  if (bytes < 1_024 * 1_024) {
    return `${(bytes / 1_024).toFixed(1)} KB`;
  }
  if (bytes < 1_024 * 1_024 * 1_024) {
    return `${(bytes / (1_024 * 1_024)).toFixed(1)} MB`;
  }
  return `${(bytes / (1_024 * 1_024 * 1_024)).toFixed(1)} GB`;
}

// ── Timestamp Formatting ─────────────────────────────────────────────────────

/**
 * Format an ISO 8601 timestamp as a wall-clock time string.
 * @example formatTimestamp("2026-09-18T14:30:05Z") → "14:30:05"
 */
export function formatTimestamp(iso: string): string {
  try {
    return format(parseISO(iso), 'HH:mm:ss');
  } catch {
    return '--:--:--';
  }
}

/**
 * Format an ISO 8601 timestamp as a human-readable relative time.
 * @example formatTimeAgo("2026-09-18T14:29:57Z") → "3 seconds ago"
 */
export function formatTimeAgo(iso: string): string {
  try {
    return formatDistanceToNow(parseISO(iso), { addSuffix: true });
  } catch {
    return 'unknown';
  }
}

// ── String Utilities ─────────────────────────────────────────────────────────

/**
 * Return the first 12 characters of a container ID for compact display.
 * @example shortId("a1b2c3d4e5f6g7h8") → "a1b2c3d4e5f6"
 */
export function shortId(id: string): string {
  return id.slice(0, 12);
}

/**
 * Capitalise the first letter of a string.
 * @example capitalize("production") → "Production"
 */
export function capitalize(str: string): string {
  return str.charAt(0).toUpperCase() + str.slice(1);
}

/**
 * Clamp a number within [min, max].
 */
export function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}
