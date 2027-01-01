/**
 * Client-side mirror of the backend canonical Resource URI rules (spec §2.6).
 * Used for the live preview in the Resource Servers admin form; the backend
 * remains authoritative.
 */

const MAX_LENGTH = 2048
const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '::1'])
const UNRESERVED = /^[A-Za-z0-9\-._~]$/
const HEX = /^[0-9a-fA-F]$/

export type CanonicalUriResult =
  | { ok: true; canonical: string }
  | { ok: false; error: string }

function removeDotSegments(path: string): string {
  let input = path
  let output = ''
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
      const idx = output.lastIndexOf('/')
      output = idx === -1 ? '' : output.slice(0, idx)
    } else if (input === '/..') {
      input = '/'
      const idx = output.lastIndexOf('/')
      output = idx === -1 ? '' : output.slice(0, idx)
    } else if (input === '.' || input === '..') {
      input = ''
    } else {
      const searchFrom = input.startsWith('/') ? 1 : 0
      const nextSlash = input.indexOf('/', searchFrom)
      if (nextSlash === -1) {
        output += input
        input = ''
      } else {
        output += input.slice(0, nextSlash)
        input = input.slice(nextSlash)
      }
    }
  }
  return output
}

function canonicalizePath(path: string): { ok: true; value: string } | { ok: false; error: string } {
  if (path === '') return { ok: true, value: '' }
  if (!path.startsWith('/')) return { ok: false, error: 'Resource URI path must be absolute.' }
  let out = ''
  for (let i = 0; i < path.length; ) {
    const ch = path[i]
    if (ch === '%') {
      if (i + 2 >= path.length || !HEX.test(path[i + 1]) || !HEX.test(path[i + 2])) {
        return { ok: false, error: 'Resource URI path has a malformed percent escape.' }
      }
      const pair = path.slice(i + 1, i + 3)
      const byte = parseInt(pair, 16)
      if (byte < 0x20 || byte === 0x7f) {
        return { ok: false, error: 'Resource URI path must not contain encoded control characters.' }
      }
      if (byte === 0x2f || byte === 0x5c) {
        return { ok: false, error: "Resource URI path must not contain percent-encoded '/' or '\\\\'." }
      }
      const decoded = byte < 128 ? String.fromCharCode(byte) : ''
      if (decoded && UNRESERVED.test(decoded)) {
        out += decoded
      } else {
        out += '%' + pair.toUpperCase()
      }
      i += 3
      continue
    }
    if (ch.charCodeAt(0) < 0x20 || ch.charCodeAt(0) === 0x7f) {
      return { ok: false, error: 'Resource URI must not contain control characters.' }
    }
    out += ch
    i += 1
  }
  const removed = removeDotSegments(out)
  if (!removed.startsWith('/')) return { ok: false, error: 'Resource URI path must be absolute.' }
  return { ok: true, value: removed }
}

export function canonicalizeResourceUri(
  raw: string,
  options: { allowLoopbackHttp?: boolean } = {},
): CanonicalUriResult {
  const allowLoopbackHttp = options.allowLoopbackHttp === true
  if (typeof raw !== 'string' || raw.length === 0) {
    return { ok: false, error: 'Resource URI is required.' }
  }
  if (raw.length > MAX_LENGTH) {
    return { ok: false, error: `Resource URI must be at most ${MAX_LENGTH} characters.` }
  }
  if (raw !== raw.trim()) {
    return { ok: false, error: 'Resource URI must not have leading or trailing whitespace.' }
  }
  if (/\s/.test(raw) || [...raw].some((ch) => ch.charCodeAt(0) < 0x20 || ch.charCodeAt(0) === 0x7f)) {
    return { ok: false, error: 'Resource URI must not contain whitespace or control characters.' }
  }
  if (raw.includes('\\')) {
    return { ok: false, error: 'Resource URI must not contain backslashes.' }
  }
  if (raw.includes('?') || raw.includes('#')) {
    return { ok: false, error: 'Resource URI must not contain a query or fragment.' }
  }
  const schemeMatch = /^([A-Za-z][A-Za-z0-9+.-]*):\/\/(.*)$/s.exec(raw)
  if (!schemeMatch) {
    return { ok: false, error: 'Resource URI must be an absolute URI with scheme and host.' }
  }
  const scheme = schemeMatch[1].toLowerCase()
  const rest = schemeMatch[2]
  if (scheme !== 'https' && scheme !== 'http') {
    return { ok: false, error: `Resource URI scheme must be https, got '${scheme}'.` }
  }
  const slashIdx = rest.indexOf('/')
  const authority = slashIdx === -1 ? rest : rest.slice(0, slashIdx)
  const rawPath = slashIdx === -1 ? '' : rest.slice(slashIdx)
  if (!authority) return { ok: false, error: 'Resource URI is missing a host.' }
  if (authority.includes('@')) {
    return { ok: false, error: 'Resource URI must not contain userinfo.' }
  }
  if (authority.includes('%')) {
    return { ok: false, error: 'Resource URI host must use punycode, not percent-encoding.' }
  }

  let host: string
  let comparisonHost: string
  let portStr: string | undefined
  if (authority.startsWith('[')) {
    const close = authority.indexOf(']')
    if (close === -1) return { ok: false, error: 'Resource URI has an invalid IPv6 host.' }
    const literal = authority.slice(1, close)
    if (!/^[0-9a-fA-F:.]+$/.test(literal)) {
      return { ok: false, error: 'Resource URI has an invalid IPv6 host.' }
    }
    const remainder = authority.slice(close + 1)
    if (remainder) {
      if (!remainder.startsWith(':')) {
        return { ok: false, error: 'Resource URI has an invalid authority.' }
      }
      portStr = remainder.slice(1)
    }
    comparisonHost = literal.toLowerCase()
    host = `[${comparisonHost}]`
  } else {
    if ((authority.match(/:/g) ?? []).length > 1) {
      return { ok: false, error: 'Resource URI has an unbracketed IPv6 host.' }
    }
    const colon = authority.lastIndexOf(':')
    let hostPart = authority
    if (colon !== -1) {
      hostPart = authority.slice(0, colon)
      portStr = authority.slice(colon + 1)
    }
    if (!hostPart) return { ok: false, error: 'Resource URI is missing a host.' }
    if (/[^\x20-\x7e]/.test(hostPart)) {
      return { ok: false, error: 'Resource URI host must be ASCII/punycode.' }
    }
    host = hostPart.toLowerCase()
    if (!/^[a-z0-9.-]+$/.test(host) || host.includes('..') || host.startsWith('.')) {
      return { ok: false, error: 'Resource URI has an invalid host.' }
    }
    comparisonHost = host
  }

  let port: number | null = null
  if (portStr !== undefined) {
    if (!/^\d+$/.test(portStr)) return { ok: false, error: 'Resource URI has an invalid port.' }
    port = Number(portStr)
    if (port < 1 || port > 65535) {
      return { ok: false, error: 'Resource URI port is out of range.' }
    }
  }

  if (scheme === 'http') {
    if (!allowLoopbackHttp) {
      return { ok: false, error: 'Resource URI must use https (http is only allowed for loopback in dev mode).' }
    }
    if (!LOOPBACK_HOSTS.has(comparisonHost)) {
      return { ok: false, error: 'http resource URI is only allowed for loopback hosts.' }
    }
  }
  const defaultPort = scheme === 'https' ? 443 : 80
  if (port === defaultPort) port = null

  const pathResult = canonicalizePath(rawPath)
  if (!pathResult.ok) return pathResult
  const canonicalPath = pathResult.value === '/' ? '' : pathResult.value
  const hostPart = port === null ? host : `${host}:${port}`
  return { ok: true, canonical: `${scheme}://${hostPart}${canonicalPath}` }
}

export function canonicalizeResourceUriString(
  raw: string,
  options: { allowLoopbackHttp?: boolean } = {},
): string | null {
  const result = canonicalizeResourceUri(raw, options)
  return result.ok ? result.canonical : null
}
