/**
 * Discovery URL helpers implementing RFC 8414 §3 path-insertion and the
 * OIDC Discovery path layout relative to the configured issuer (spec §3.1).
 */
export interface DiscoveryPaths {
  issuerPath: string
  oidcPath: string
  rfc8414Path: string
  oidcUrl: string | null
  rfc8414Url: string | null
  jwksUrl: string | null
  wrongWellKnownPath: string
}

export function getIssuerPath(issuer?: string | null): string {
  if (!issuer) return ''
  try {
    return new URL(issuer).pathname.replace(/\/+$/, '')
  } catch {
    return ''
  }
}

export function getIssuerOrigin(issuer?: string | null): string {
  if (!issuer) return ''
  try {
    return new URL(issuer).origin
  } catch {
    return ''
  }
}

export function buildDiscoveryPaths(issuer?: string | null): DiscoveryPaths {
  const issuerPath = getIssuerPath(issuer)
  const origin = getIssuerOrigin(issuer)
  const oidcPath = `${issuerPath}/.well-known/openid-configuration`
  const rfc8414Path = issuerPath
    ? `/.well-known/oauth-authorization-server${issuerPath}`
    : '/.well-known/oauth-authorization-server'
  // For a path-prefixed issuer the no-path RFC 8414 URL is a wrong variant;
  // for a no-path issuer an arbitrary suffix is a wrong variant.
  const wrongWellKnownPath = issuerPath
    ? '/.well-known/oauth-authorization-server'
    : '/.well-known/oauth-authorization-server/not-configured'
  return {
    issuerPath,
    oidcPath,
    rfc8414Path,
    oidcUrl: origin ? `${origin}${oidcPath}` : null,
    rfc8414Url: origin ? `${origin}${rfc8414Path}` : null,
    jwksUrl: origin ? `${origin}/.well-known/jwks.json` : null,
    wrongWellKnownPath,
  }
}
