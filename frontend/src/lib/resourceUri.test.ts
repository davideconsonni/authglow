import { describe, expect, it } from 'vitest'
import { canonicalizeResourceUri, canonicalizeResourceUriString } from './resourceUri'

describe('canonicalizeResourceUri (spec §2.6 vectors)', () => {
  it.each([
    ['HTTPS://MCP.Example.COM/MCP', 'https://mcp.example.com/MCP'],
    ['https://mcp.example.com:443/mcp', 'https://mcp.example.com/mcp'],
    ['https://mcp.example.com/', 'https://mcp.example.com'],
    ['https://mcp.example.com:8443', 'https://mcp.example.com:8443'],
    ['https://mcp.example.com/a/../b', 'https://mcp.example.com/b'],
    ['https://mcp.example.com/%7Euser', 'https://mcp.example.com/~user'],
    ['https://mcp.example.com/a/%2e%2e/b', 'https://mcp.example.com/b'],
    ['https://mcp.example.com/%41%7e', 'https://mcp.example.com/A~'],
    ['https://mcp.example.com/a%3ab', 'https://mcp.example.com/a%3Ab'],
    ['https://mcp.example.com/a//b', 'https://mcp.example.com/a//b'],
  ])('%s -> %s', (input, expected) => {
    expect(canonicalizeResourceUriString(input)).toBe(expected)
  })

  it.each([
    'https://mcp.example.com/a%2fb',
    'https://mcp.example.com/a%5Cb',
    'https://mcp.example.com/a%00b',
    'https://mcp.example.com/a%2',
    'mcp.example.com',
    'http://mcp.example.com/mcp',
    'https://mcp.example.com/x?y=1',
    'https://mcp.example.com/x#fragment',
    'https://user:pass@mcp.example.com/mcp',
  ])('rejects %s', (input) => {
    expect(canonicalizeResourceUri(input).ok).toBe(false)
  })

  it('allows loopback http only when explicitly enabled', () => {
    expect(canonicalizeResourceUri('http://localhost:8000/mcp').ok).toBe(false)
    expect(
      canonicalizeResourceUri('http://localhost:8000/mcp', { allowLoopbackHttp: true }),
    ).toEqual({ ok: true, canonical: 'http://localhost:8000/mcp' })
  })
})
