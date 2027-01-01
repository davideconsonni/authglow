// @vitest-environment jsdom
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { JwtDecoder } from './JwtDecoder'

const ISSUER = 'https://auth.example.com/tenant'
const RESOURCE = 'https://api.example.com/mcp'
const NOW = Math.floor(Date.now() / 1000)

let jwks: { keys: Array<Record<string, unknown>> }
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

function header(overrides: Record<string, unknown> = {}) {
  return { alg: 'RS256', typ: 'at+jwt', kid: 'kid-1', ...overrides }
}

function payload(overrides: Record<string, unknown> = {}) {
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

const mockApi = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../../lib/api', () => ({ api: mockApi }))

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

beforeEach(() => {
  vi.clearAllMocks()
  mockApi.get.mockImplementation((path: string) => {
    if (path === '/api/meta') return Promise.resolve({ demo_mode: false, issuer: ISSUER })
    if (path === '/.well-known/jwks.json') return Promise.resolve(jwks)
    return Promise.resolve({})
  })
})

async function verifyToken(token: string, resource = RESOURCE) {
  render(
    <JwtDecoder response={JSON.stringify({ access_token: token })} resource={resource} />,
  )
  fireEvent.click(screen.getByTestId('verify-with-jwks'))
  await screen.findByTestId('jwks-verify-result')
}

describe('JwtDecoder bound-token panel', () => {
  it('leaves legacy token output unchanged (no bound highlights or verifier)', async () => {
    const legacyToken = await signToken(
      { alg: 'RS256', kid: 'kid-1' },
      { iss: ISSUER, aud: 'legacy-client', exp: NOW + 300, sub: 'user-1', jti: 'j1' },
    )
    render(<JwtDecoder response={JSON.stringify({ access_token: legacyToken })} />)
    expect(screen.queryByTestId('bound-token-claims')).not.toBeInTheDocument()
    expect(screen.queryByTestId('verify-with-jwks')).not.toBeInTheDocument()
    expect(screen.getByText(/legacy-client/)).toBeInTheDocument()
  })

  it('highlights typ, aud, client_id, azp and scope for bound tokens', async () => {
    const token = await signToken(header(), payload())
    render(<JwtDecoder response={JSON.stringify({ access_token: token })} resource={RESOURCE} />)
    expect(screen.getByTestId('bound-token-claims')).toBeInTheDocument()
    expect(screen.getByTestId('bound-claim-typ')).toHaveTextContent('at+jwt')
    expect(screen.getByTestId('bound-claim-aud')).toHaveTextContent(RESOURCE)
    expect(screen.getByTestId('bound-claim-client_id')).toHaveTextContent('client-1')
    expect(screen.getByTestId('bound-claim-azp')).toHaveTextContent('client-1')
    expect(screen.getByTestId('bound-claim-scope')).toHaveTextContent('mcp:tools')
  })

  it('fetches JWKS and reports a passing verification', async () => {
    const token = await signToken(header(), payload())
    await verifyToken(token)

    expect(mockApi.get).toHaveBeenCalledWith('/.well-known/jwks.json')
    expect(screen.getByTestId('jwks-verify-overall')).toHaveTextContent(
      'Token is valid for the selected resource',
    )
    for (const id of ['typ', 'cnf', 'alg', 'signature', 'issuer', 'expiry', 'audience']) {
      expect(screen.getByTestId(`verify-check-${id}`)).toHaveAttribute('data-ok', 'true')
    }
    expect(screen.getByTestId('jwks-verify-note')).toHaveTextContent(
      /cannot observe live revocations/,
    )
    expect(screen.getByTestId('jwks-verify-note')).toHaveTextContent(/introspection/)
    expect(screen.getByTestId('jwks-verify-note')).toHaveTextContent(/all-or-nothing/)
  })

  it('rejects typ=JWT with a clear reason', async () => {
    const token = await signToken(header({ typ: 'JWT' }), payload())
    await verifyToken(token)

    expect(screen.getByTestId('jwks-verify-overall')).toHaveTextContent('Token rejected')
    expect(screen.getByTestId('verify-check-typ')).toHaveAttribute('data-ok', 'false')
    expect(screen.getByTestId('verify-check-typ')).toHaveTextContent(/typ=JWT rejected/)
    expect(screen.getByTestId('verify-check-signature')).toHaveAttribute('data-ok', 'true')
  })

  it('rejects a missing typ header', async () => {
    const token = await signToken({ alg: 'RS256', kid: 'kid-1' }, payload())
    await verifyToken(token)
    expect(screen.getByTestId('verify-check-typ')).toHaveAttribute('data-ok', 'false')
    expect(screen.getByTestId('verify-check-typ')).toHaveTextContent(/missing typ/)
  })

  it('rejects tokens carrying cnf', async () => {
    const token = await signToken(header(), payload({ cnf: { jkt: 'thumbprint' } }))
    await verifyToken(token)

    expect(screen.getByTestId('jwks-verify-overall')).toHaveTextContent('Token rejected')
    expect(screen.getByTestId('verify-check-cnf')).toHaveAttribute('data-ok', 'false')
    expect(screen.getByTestId('verify-check-cnf')).toHaveTextContent(/cnf/)
  })

  it('reports audience mismatch against the selected resource', async () => {
    const token = await signToken(header(), payload({ aud: 'https://other.example/mcp' }))
    await verifyToken(token)
    expect(screen.getByTestId('verify-check-audience')).toHaveAttribute('data-ok', 'false')
    expect(screen.getByTestId('verify-check-audience')).toHaveTextContent(
      /does not match selected resource/,
    )
  })
})
