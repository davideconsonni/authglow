/**
 * Offline resource-bound access-token verification against a JWKS document
 * (spec §3.6 / §3.8 / §13.8).
 *
 * Enforces RS256 signature + `kid`, exact `iss`, `exp`, exact `aud`, JOSE
 * header `typ` in `{at+jwt, application/at+jwt}` and rejects tokens carrying
 * `cnf` (Bearer-only resource-bound tokens). Live revocation/policy checks
 * require introspection and are explicitly out of scope here.
 */
export const BOUND_TOKEN_TYPS = new Set(['at+jwt', 'application/at+jwt'])

export interface JwkKey {
  kty?: string
  kid?: string
  alg?: string
  use?: string
  n?: string
  e?: string
  [key: string]: unknown
}

export interface JwksDocument {
  keys?: JwkKey[]
}

export type VerifyCheckId =
  | 'format'
  | 'typ'
  | 'cnf'
  | 'alg'
  | 'signature'
  | 'issuer'
  | 'expiry'
  | 'audience'

export interface VerifyCheck {
  id: VerifyCheckId
  label: string
  ok: boolean
  reason?: string
}

export interface VerifyResult {
  ok: boolean
  checks: VerifyCheck[]
}

export interface VerifyBoundTokenParams {
  token: string
  jwks?: JwksDocument | null
  expectedIssuer?: string | null
  expectedAudience?: string | null
  nowSeconds?: number
}

type JsonObject = Record<string, unknown>

function base64UrlToBytes(segment: string): Uint8Array {
  const base64 = segment.replace(/-/g, '+').replace(/_/g, '/')
  const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, '=')
  const binary = atob(padded)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i)
  return bytes
}

function decodeJsonSegment(segment: string): JsonObject | null {
  try {
    const parsed = JSON.parse(new TextDecoder().decode(base64UrlToBytes(segment)))
    return parsed && typeof parsed === 'object' ? (parsed as JsonObject) : null
  } catch {
    return null
  }
}

function failed(id: VerifyCheckId, label: string, reason: string): VerifyCheck {
  return { id, label, ok: false, reason }
}

function passed(id: VerifyCheckId, label: string, reason?: string): VerifyCheck {
  return reason ? { id, label, ok: true, reason } : { id, label, ok: true }
}

function checkTyp(header: JsonObject): VerifyCheck {
  const value = header.typ
  if (typeof value !== 'string' || !value.trim()) {
    return failed('typ', 'JOSE header typ', 'missing typ (must be at+jwt or application/at+jwt)')
  }
  const normalized = value.trim().toLowerCase()
  if (normalized === 'jwt') {
    return failed('typ', 'JOSE header typ', 'typ=JWT rejected (ID tokens are not accepted)')
  }
  if (!BOUND_TOKEN_TYPS.has(normalized)) {
    return failed(
      'typ',
      'JOSE header typ',
      `typ=${value} rejected (must be at+jwt or application/at+jwt)`,
    )
  }
  return passed('typ', 'JOSE header typ', value)
}

function checkCnf(payload: JsonObject): VerifyCheck {
  if (Object.prototype.hasOwnProperty.call(payload, 'cnf') && payload.cnf != null) {
    return failed(
      'cnf',
      'No cnf claim',
      'token carries cnf — resource-bound tokens are Bearer-only and DPoP-bound tokens are rejected offline',
    )
  }
  return passed('cnf', 'No cnf claim')
}

async function checkSignature(
  tokenParts: string[],
  header: JsonObject,
  jwks?: JwksDocument | null,
): Promise<{ alg: VerifyCheck; signature: VerifyCheck }> {
  const alg = header.alg
  if (alg !== 'RS256') {
    return {
      alg: failed('alg', 'RS256 algorithm', `alg=${String(alg ?? 'missing')} rejected (RS256 required)`),
      signature: failed('signature', 'RS256 signature', 'signature not checked: alg is not RS256'),
    }
  }
  const algCheck = passed('alg', 'RS256 algorithm')

  const kid = header.kid
  if (typeof kid !== 'string' || !kid) {
    return {
      alg: algCheck,
      signature: failed('signature', 'RS256 signature', 'missing kid header'),
    }
  }
  const keys = Array.isArray(jwks?.keys) ? jwks?.keys ?? [] : []
  const key = keys.find((candidate) => candidate && candidate.kid === kid)
  if (!key) {
    return {
      alg: algCheck,
      signature: failed('signature', 'RS256 signature', `no JWKS key matches kid '${kid}'`),
    }
  }
  if (key.kty && key.kty !== 'RSA') {
    return {
      alg: algCheck,
      signature: failed('signature', 'RS256 signature', `JWKS key '${kid}' is not an RSA key`),
    }
  }
  if (typeof globalThis.crypto?.subtle?.importKey !== 'function') {
    return {
      alg: algCheck,
      signature: failed('signature', 'RS256 signature', 'WebCrypto subtle API is unavailable'),
    }
  }
  try {
    const cryptoKey = await globalThis.crypto.subtle.importKey(
      'jwk',
      key as JsonWebKey,
      { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' },
      false,
      ['verify'],
    )
    const signingInput = new TextEncoder().encode(`${tokenParts[0]}.${tokenParts[1]}`)
    const signature = base64UrlToBytes(tokenParts[2])
    const valid = await globalThis.crypto.subtle.verify(
      'RSASSA-PKCS1-v1_5',
      cryptoKey,
      signature as unknown as BufferSource,
      signingInput as unknown as BufferSource,
    )
    if (!valid) {
      return {
        alg: algCheck,
        signature: failed('signature', 'RS256 signature', `signature invalid for kid '${kid}'`),
      }
    }
    return {
      alg: algCheck,
      signature: passed('signature', 'RS256 signature', `verified with kid '${kid}'`),
    }
  } catch (err) {
    const detail = err instanceof Error ? err.message : String(err)
    return {
      alg: algCheck,
      signature: failed('signature', 'RS256 signature', `verification error: ${detail}`),
    }
  }
}

function checkIssuer(payload: JsonObject, expectedIssuer?: string | null): VerifyCheck {
  if (!expectedIssuer) {
    return failed('issuer', 'Issuer (iss)', 'configured issuer unavailable')
  }
  if (typeof payload.iss !== 'string' || payload.iss !== expectedIssuer) {
    return failed(
      'issuer',
      'Issuer (iss)',
      `iss '${String(payload.iss ?? 'missing')}' does not match expected issuer '${expectedIssuer}'`,
    )
  }
  return passed('issuer', 'Issuer (iss)', payload.iss)
}

function checkExpiry(payload: JsonObject, nowSeconds: number): VerifyCheck {
  const exp = payload.exp
  if (typeof exp !== 'number' || !Number.isFinite(exp)) {
    return failed('expiry', 'Expiry (exp)', 'missing or invalid exp claim')
  }
  if (nowSeconds >= exp) {
    return failed('expiry', 'Expiry (exp)', `token expired at ${new Date(exp * 1000).toISOString()}`)
  }
  return passed('expiry', 'Expiry (exp)', `valid until ${new Date(exp * 1000).toISOString()}`)
}

function checkAudience(payload: JsonObject, expectedAudience?: string | null): VerifyCheck {
  const expected = expectedAudience?.trim()
  if (!expected) {
    return failed('audience', 'Audience vs selected resource', 'no Resource Server selected')
  }
  if (typeof payload.aud !== 'string' || payload.aud !== expected) {
    return failed(
      'audience',
      'Audience vs selected resource',
      `aud '${String(payload.aud ?? 'missing')}' does not match selected resource '${expected}'`,
    )
  }
  return passed('audience', 'Audience vs selected resource', payload.aud)
}

export async function verifyBoundTokenWithJwks(
  params: VerifyBoundTokenParams,
): Promise<VerifyResult> {
  const parts = params.token.split('.')
  const header = parts.length === 3 ? decodeJsonSegment(parts[0]) : null
  const payload = parts.length === 3 ? decodeJsonSegment(parts[1]) : null
  if (parts.length !== 3 || !header || !payload) {
    const checks = [failed('format', 'JWT parsing', 'token is not a three-part JWT')]
    return { ok: false, checks }
  }

  const nowSeconds = params.nowSeconds ?? Math.floor(Date.now() / 1000)
  const { alg, signature } = await checkSignature(parts, header, params.jwks)
  const checks: VerifyCheck[] = [
    checkTyp(header),
    checkCnf(payload),
    alg,
    signature,
    checkIssuer(payload, params.expectedIssuer),
    checkExpiry(payload, nowSeconds),
    checkAudience(payload, params.expectedAudience),
  ]
  return { ok: checks.every((check) => check.ok), checks }
}
