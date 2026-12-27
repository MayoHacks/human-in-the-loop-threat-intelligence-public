import type { NetworkDiscoveryMode } from "./network";

/**
 * `active` includes everything `passive` allows (ADR-0032 D3), so both show the local network
 * views. Kept apart from the API client so that pages can use it while a test replaces the client.
 */
export function isDataMode(mode: NetworkDiscoveryMode | undefined): boolean {
  return mode === "passive" || mode === "active";
}
