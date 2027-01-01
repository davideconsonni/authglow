// View models, defaults and canonicalization preview for Resource Servers.

export type ResourceServerKind = 'mcp_server' | 'api'
export type ClientAccessPolicy = 'restricted' | 'any_client' | 'disabled'
export type ResourceServerGrantStatus = 'active' | 'revoked'

export interface ResourceServerScope {
  name: string
  display_name?: string | null
  description: string
}

export interface ResourceServer {
  resource_server_id: string
  name: string
  description?: string | null
  resource_uri: string
  kind: ResourceServerKind
  client_access_policy: ClientAccessPolicy
  allowed_scopes: ResourceServerScope[]
  introspection_client_id?: string | null
  logo_uri?: string | null
  documentation_uri?: string | null
  policy_uri?: string | null
  tos_uri?: string | null
  access_token_lifetime?: number | null
  is_active: boolean
  created_at?: string
  updated_at?: string
  created_by?: string | null
  updated_by?: string | null
}

export interface ResourceServerClientGrant {
  grant_id: string
  resource_server_id: string
  client_id: string
  scopes: string[]
  allow_user_delegation: boolean
  allow_client_credentials: boolean
  status: ResourceServerGrantStatus
  revoked_at?: string | null
  revoked_by?: string | null
  revoked_reason?: string | null
}

export function defaultPolicyForKind(kind: ResourceServerKind): ClientAccessPolicy {
  return kind === 'mcp_server' ? 'any_client' : 'restricted'
}

export const POLICY_HELPER_COPY =
  'The client access policy governs user-delegated flows only. User consent is still required for any_client. ' +
  'client_access_policy=disabled blocks user-delegated flows only and is not a valid explicit M2M grant. ' +
  'Resource Server is_active=false blocks all flows including M2M.'

export interface CanonicalPreview {
  canonical: string | null
  error: string | null
}

const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '::1'])
const UNRESERVED = /^[A-Za-z0-9\-._~]$/
const HEX2 = /^[0-9a-fA-F]{2}$/
const HOST_RE = /^[a-z0-9.-]+$/

function hasControlCharacters(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i)
    if (code <= 0x1f || code === 0x7f) return true
  }
  return false
}

function hasNonAscii(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    if (value.charCodeAt(i) > 0x7f) return true
  }
  return false
}

function removeDotSegments(path: string): string {
  let input = path
  const output: string[] = []
  while (input.length > 0) {
    if (input.startsWith('../')) {
      input = input.slice(3)
    } else if (input.startsWith('./')) {
      input = input.slice(2)
    } else if (input.startsWith('/./')) {
      input = '/' + input.slice(3)
    } else if (input === '/.') {
      input = '/'
    } else if (input.startsWith('/../')) {
      input = '/' + input.slice(4)
      output.pop()
    } else if (input === '/..') {
      input = '/'
      output.pop()
    } else if (input === '.' || input === '..') {
      input = ''
    } else {
      const nextSlash = input.startsWith('/') ? input.indexOf('/', 1) : input.indexOf('/')
      if (nextSlash === -1) {
        output.push(input)
        input = ''
      } else {
        output.push(input.slice(0, nextSlash))
        input = input.slice(nextSlash)
      }
    }
  }
  return output.join('')
}

function decodePath(path: string): string {
  let out = ''
  let i = 0
  while (i < path.length) {
    const ch = path[i]
    const code = ch.charCodeAt(0)
    if (code <= 0x20 || code === 0x7f) {
      throw new Error('resource URI contains control characters or whitespace')
    }
    if (ch === '%') {
      if (i + 2 >= path.length) throw new Error('malformed percent escape')
      const hex = path.slice(i + 1, i + 3)
      if (!HEX2.test(hex)) throw new Error('malformed percent escape')
      const value = parseInt(hex, 16)
      if (value <= 0x1f || value === 0x7f) {
        throw new Error('percent-encoded control character')
      }
      if (value === 0x2f || value === 0x5c) {
        throw new Error("percent-encoded '/' or '\\\\' is not allowed")
      }
      const decoded = String.fromCharCode(value)
      out += UNRESERVED.test(decoded) ? decoded : `%${hex.toUpperCase()}`
      i += 3
      continue
    }
    out += ch
    i += 1
  }
  return out
}

/**
 * Mirror of the backend canonicalizer for the live creation preview.
 * The backend remains authoritative; this lets the operator see the exact
 * canonical form and reject obviously invalid URIs before submitting.
 */
export function canonicalizeResourceUri(
  raw: string,
  allowLoopbackHttp = false,
): CanonicalPreview {
  try {
    if (!raw) throw new Error('Resource URI is required')
    if (raw.length > 2048) throw new Error('Resource URI must be at most 2048 characters')
    if (raw !== raw.trim()) throw new Error('Resource URI must not have leading or trailing whitespace')
    if (hasControlCharacters(raw)) throw new Error('Resource URI contains control characters')
    if (raw.includes('\\')) throw new Error('Resource URI must not contain backslashes')
    if (/\s/.test(raw)) throw new Error('Resource URI must not contain whitespace')
    if (raw.includes('#')) throw new Error('Resource URI must not contain a fragment')
    if (raw.includes('?')) throw new Error('Resource URI must not contain a query')
    const schemeSep = raw.indexOf('://')
    if (schemeSep <= 0) throw new Error('Resource URI must be an absolute URI with scheme and host')
    const schemeRaw = raw.slice(0, schemeSep)
    if (!/^[A-Za-z][A-Za-z0-9+.-]*$/.test(schemeRaw)) throw new Error('Invalid scheme')
    const scheme = schemeRaw.toLowerCase()
    if (scheme !== 'https' && scheme !== 'http') throw new Error(`Unsupported scheme: ${schemeRaw}`)
    const remainder = raw.slice(schemeSep + 3)
    const slashIdx = remainder.indexOf('/')
    const authority = slashIdx === -1 ? remainder : remainder.slice(0, slashIdx)
    const rawPath = slashIdx === -1 ? '' : remainder.slice(slashIdx)
    if (!authority) throw new Error('Resource URI is missing a host')
    if (authority.includes('@')) throw new Error('Resource URI must not contain userinfo')
    if (authority.includes('%')) throw new Error('Resource URI host must not contain percent escapes')

    let host = ''
    let port: number | null = null
    if (authority.startsWith('[')) {
      const closing = authority.indexOf(']')
      if (closing === -1) throw new Error('Invalid IPv6 host')
      host = `[${authority.slice(1, closing).toLowerCase()}]`
      const rest = authority.slice(closing + 1)
      if (rest) {
        if (!rest.startsWith(':')) throw new Error('Invalid authority')
        const portRaw = rest.slice(1)
        if (!/^[0-9]+$/.test(portRaw)) throw new Error('Invalid port')
        port = parseInt(portRaw, 10)
      }
    } else {
      if ((authority.match(/:/g) || []).length > 1) throw new Error('Invalid authority')
      const colon = authority.lastIndexOf(':')
      const hostRaw = colon === -1 ? authority : authority.slice(0, colon)
      if (colon !== -1) {
        const portRaw = authority.slice(colon + 1)
        if (!/^[0-9]+$/.test(portRaw)) throw new Error('Invalid port')
        port = parseInt(portRaw, 10)
      }
      host = hostRaw.toLowerCase()
      if (!host) throw new Error('Resource URI is missing a host')
      if (hasNonAscii(host)) throw new Error('Resource URI host must be ASCII/punycode')
      if (!HOST_RE.test(host)) throw new Error('Invalid host')
    }
    if (port !== null && (port < 1 || port > 65535)) throw new Error('Port out of range')
    const bareHost = host.startsWith('[') ? host.slice(1, -1) : host
    if (scheme === 'http') {
      if (!LOOPBACK_HOSTS.has(bareHost)) throw new Error('HTTPS is required for non-loopback hosts')
      if (!allowLoopbackHttp) throw new Error('Loopback HTTP is only allowed in explicit dev mode')
    }
    const defaultPort = scheme === 'https' ? 443 : 80
    if (port === defaultPort) port = null
    const netloc = port === null ? host : `${host}:${port}`
    let path = decodePath(rawPath)
    path = removeDotSegments(path)
    if (path === '/') path = ''
    if (path && !path.startsWith('/')) path = '/' + path
    const canonical = `${scheme}://${netloc}${path}`
    if (canonical.length > 2048) throw new Error('Resource URI is too long')
    return { canonical, error: null }
  } catch (err) {
    return { canonical: null, error: err instanceof Error ? err.message : 'Invalid Resource URI' }
  }
}
