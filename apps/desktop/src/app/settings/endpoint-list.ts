import type { CustomEndpoint } from '@/types/hermes'

/**
 * Keys `ollama launch hermes` writes next to the user's own endpoint: `ollama-launch`, and
 * `ollama-launch-claude` for the desktop variant it calls `hermes-desktop`.
 */
export function isLauncherEndpointId(id: string): boolean {
  const lowered = id.toLowerCase()

  return lowered.endsWith('-launch') || lowered.includes('-launch-')
}

function endpointKey(endpoint: CustomEndpoint): string {
  // The endpoint's identity as the list can see it: the address (trailing slash ignored, case
  // folded) and which account it authenticates as. The preview is the key_env name, or the
  // redacted tail of an older plaintext key; no key at all compares as no key.
  const url = endpoint.base_url.trim().replace(/\/+$/, '').toLowerCase()
  const credential = endpoint.has_api_key ? endpoint.api_key_preview ?? 'set' : ''

  return `${url}\u0000${credential}`
}

/**
 * One row per endpoint. A current gateway already folds these rows; an older one still sends both
 * `ollama` and `ollama-launch` for one server, so hide the launcher's row when a named row has the
 * same address and the same credential. Two rows the user named are never collapsed here — only
 * the gateway knows whether their keys really match, and hiding a real second account would be
 * worse than showing an extra row.
 */
export function visibleEndpoints(endpoints: readonly CustomEndpoint[]): CustomEndpoint[] {
  const named = new Set(endpoints.filter(endpoint => !isLauncherEndpointId(endpoint.id)).map(endpointKey))

  return endpoints.filter(
    endpoint => !(isLauncherEndpointId(endpoint.id) && named.has(endpointKey(endpoint)))
  )
}
