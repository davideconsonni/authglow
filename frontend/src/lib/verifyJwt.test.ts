// @vitest-environment node
import { beforeAll, describe, expect, it } from 'vitest'
import { verifyBoundTokenWithJwks, type JwksDocument } from './verifyJwt'

const NOW = 1_800_000_000
const ISSUER = 'https://auth.example.com/tenant'
const RESOURCE = 'https://api.example.com/mcp'

let jwks: JwksDocument
let privateKey: CryptoKey

function b64url(input: Uint8Array | string): string {
  const bytes = typeof input === 'string' ? new TextEncoder().encode(input) : input
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

async function signToken(
  header: Record<string, unknown>,
  payload: Record<string, unknown>,
): Promise<string> {
  const encodedHeader = b64url(JSON.stringify(header))
  const encodedPayload = b64url(JSON.stringify(payload))
  const signature = await crypto.subtle.sign(
    'RSASSA-PKCS1-v1_5',
    privateKey,
    new TextEncoder().encode(`${encodedHeader}.${encodedPayload}`),
  )
  return `${encodedHeader}.${encodedPayload}.${b64url(new Uint8Array(signature))}`
}

function basePayload(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    iss: ISSUER,
    aud: RESOURCE,
    exp: NOW + 300,
    iat: NOW,
    client_id: 'client-1',
    azp: 'client-1',
    scope: 'mcp:tools',
    jti: 'jti-1',
    sub: 'user-1',
    ...overrides,
  }
}

function baseHeader(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return { alg: 'RS256', typ: 'at+jwt', kid: 'kid-1', ...overrides }
}

function verify(token: string, overrides: Record<string, unknown> = {}) {
  return verifyBoundTokenWithJwks({
    token,
    jwks,
    expectedIssuer: ISSUER,
    expectedAudience: RESOURCE,
    nowSeconds: NOW,
    ...overrides,
  })
}

function check(result: Awaited<ReturnType<typeof verify>>, id: string) {
  return result.checks.find((candidate) => candidate.id === id)
}

beforeAll(async () => {
  const keyPair = await crypto.subtle.generateKey(
    {
      name: 'RSASSA-PKCS1-v1_5',
      modulusLength: 2048,
      publicExponent: new Uint8Array([1, 0, 1]),
      hash: 'SHA-256',
    },
    true,
    ['sign', 'verify'],
  )
  privateKey = keyPair.privateKey
  const publicJwk = await crypto.subtle.exportKey('jwk', keyPair.publicKey)
  jwks = { keys: [{ ...publicJwk, kid: 'kid-1', alg: 'RS256', use: 'sig' }] }
})

describe('verifyBoundTokenWithJwks', () => {
  it('accepts a valid at+jwt bound token with exact iss/aud/exp and no cnf', async () => {
    const token = await signToken(baseHeader(), basePayload())
    const result = await verify(token)
    expect(result.ok).toBe(true)
    expect(result.checks.every((c) => c.ok)).toBe(true)
    expect(result.checks.map((c) => c.id)).toEqual([
      'typ',
      'cnf',
      'alg',
      'signature',
      'issuer',
      'expiry',
      'audience',
    ])
  })

  it('accepts application/at+jwt case-insensitively', async () => {
    const token = await signToken(baseHeader({ typ: 'Application/AT+JWT' }), basePayload())
    const result = await verify(token)
    expect(result.ok).toBe(true)
    expect(check(result, 'typ')?.ok).toBe(true)
  })

  it('rejects typ=JWT even with a valid signature and claims', async () => {
    const token = await signToken(baseHeader({ typ: 'JWT' }), basePayload())
    const result = await verify(token)
    expect(result.ok).toBe(false)
    const typ = check(result, 'typ')
    expect(typ?.ok).toBe(false)
    expect(typ?.reason).toMatch(/typ=JWT/)
    expect(check(result, 'signature')?.ok).toBe(true)
  })

  it('rejects a missing typ and any other typ value', async () => {
    const missing = await verify(await signToken({ alg: 'RS256', kid: 'kid-1' }, basePayload()))
    expect(check(missing, 'typ')?.ok).toBe(false)
    expect(check(missing, 'typ')?.reason).toMatch(/missing typ/)

    const other = await verify(await signToken(baseHeader({ typ: 'dpop+jwt' }), basePayload()))
    expect(other.ok).toBe(false)
    expect(check(other, 'typ')?.ok).toBe(false)
    expect(check(other, 'typ')?.reason).toMatch(/dpop\+jwt/)
  })

  it('rejects tokens carrying cnf (Bearer-only)', async () => {
    const token = await signToken(
      baseHeader(),
      basePayload({ cnf: { jkt: 'thumbprint' } }),
    )
    const result = await verify(token)
    expect(result.ok).toBe(false)
    const cnf = check(result, 'cnf')
    expect(cnf?.ok).toBe(false)
    expect(cnf?.reason).toMatch(/cnf/)
  })

  it('reports audience mismatch and a missing selected resource', async () => {
    const token = await signToken(baseHeader(), basePayload({ aud: RESOURCE }))

    const wrongResource = await verify(token, { expectedAudience: 'https://other.example/mcp' })
    expect(wrongResource.ok).toBe(false)
    expect(check(wrongResource, 'audience')?.ok).toBe(false)
    expect(check(wrongResource, 'audience')?.reason).toMatch(/does not match selected resource/)

    const noResource = await verify(token, { expectedAudience: null })
    expect(check(noResource, 'audience')?.ok).toBe(false)
    expect(check(noResource, 'audience')?.reason).toMatch(/no Resource Server selected/)
  })

  it('reports issuer mismatch and expiry', async () => {
    const wrongIssuer = await verify(
      await signToken(baseHeader(), basePayload({ iss: 'https://evil.example' })),
    )
    expect(check(wrongIssuer, 'issuer')?.ok).toBe(false)

    const expired = await verify(await signToken(baseHeader(), basePayload({ exp: NOW - 1 })))
    expect(expired.ok).toBe(false)
    expect(check(expired, 'expiry')?.ok).toBe(false)
    expect(check(expired, 'expiry')?.reason).toMatch(/expired/)
  })

  it('rejects a tampered signature, unknown kid and non-RS256 alg', async () => {
    const token = await signToken(baseHeader(), basePayload())
    const [header, payload, signature] = token.split('.')
    const tampered = `${header}.${payload}.${signature.slice(0, -4)}AAAA`
    const tamperedResult = await verify(tampered)
    expect(tamperedResult.ok).toBe(false)
    expect(check(tamperedResult, 'signature')?.ok).toBe(false)

    const unknownKid = await verify(
      await signToken(baseHeader({ kid: 'other-kid' }), basePayload()),
    )
    expect(check(unknownKid, 'signature')?.ok).toBe(false)
    expect(check(unknownKid, 'signature')?.reason).toMatch(/no JWKS key matches/)

    const hs256 = await verify(await signToken(baseHeader({ alg: 'HS256' }), basePayload()))
    expect(check(hs256, 'alg')?.ok).toBe(false)
    expect(check(hs256, 'signature')?.ok).toBe(false)
  })

  it('rejects malformed tokens', async () => {
    const result = await verify('not-a-jwt')
    expect(result.ok).toBe(false)
    expect(check(result, 'format')?.ok).toBe(false)
  })
})
