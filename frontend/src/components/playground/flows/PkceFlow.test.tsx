// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { PkceFlow } from './PkceFlow'

const mockStore = vi.hoisted(() => ({
  clientId: 'pkce-client',
  redirectUri: 'https://app.example/cb',
  scopes: 'openid profile',
  state: 'st-1',
  nonce: 'nonce-1',
  resource: '',
  codeVerifier: '',
  codeChallenge: '',
  accessToken: '',
  refreshToken: '',
  apiKey: '',
  clientSecret: '',
  setClientId: vi.fn(),
  setRedirectUri: vi.fn(),
  setScopes: vi.fn(),
  setResource: vi.fn(),
  setState: vi.fn(),
  setNonce: vi.fn(),
  setCodeVerifier: vi.fn(),
  setCodeChallenge: vi.fn(),
  setAccessToken: vi.fn(),
  setRefreshToken: vi.fn(),
  setApiKey: vi.fn(),
  persistTokens: vi.fn(),
}))

vi.mock('../../../stores/playgroundStore', () => ({
  usePlaygroundStore: () => mockStore,
  generateState: () => 'generated-state',
  generatePkceVerifier: () => 'pkce-verifier',
  generatePkceChallenge: async () => 'pkce-challenge',
}))

const RESOURCE_SERVERS = [
  {
    resource_server_id: 'rs-1',
    name: 'Example MCP Server',
    resource_uri: 'https://mcp.example.com/mcp',
    kind: 'mcp_server',
    client_access_policy: 'any_client',
    allowed_scopes: [{ name: 'mcp:tools', description: 'Call tools' }],
    is_active: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
]

const mockApi = vi.hoisted(() => ({
  postForm: vi.fn(),
  post: vi.fn(),
  get: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
}))
vi.mock('../../../lib/api', () => ({ api: mockApi }))

vi.mock('../../../lib/oauthCrypto', () => ({
  generateOAuthNonce: () => 'nonce-1',
  parseAuthorizationCallback: vi.fn(() => 'parsed-code'),
  readJwtClaim: vi.fn(() => 'nonce-1'),
  PLAYGROUND_TRANSACTION_KEY: 'pg_tx',
}))

beforeEach(() => {
  vi.clearAllMocks()
  mockStore.resource = ''
  mockApi.get.mockImplementation((url: string) =>
    url === '/api/resource-servers' ? Promise.resolve(RESOURCE_SERVERS) : Promise.resolve({ scopes: [] }),
  )
  mockApi.postForm.mockResolvedValue({ access_token: 'at-1' })
})

describe('PkceFlow', () => {
  it('walks config → pkce → authorize → exchange → tokens', async () => {
    render(<PkceFlow />)
    expect(screen.getByText(/PKCE \(Proof Key for Code Exchange\)/)).toBeInTheDocument()

    fireEvent.click(screen.getByText('Next'))
    expect(screen.getByText('Code Verifier (auto-generated)')).toBeInTheDocument()

    fireEvent.click(screen.getByText(/Generate PKCE & Continue/))
    await screen.findByText('Open in Browser')
    expect(mockStore.setCodeVerifier).toHaveBeenCalledWith('pkce-verifier')

    fireEvent.click(screen.getByText('I have the code'))
    expect(screen.getByTestId('pkce-callback-url')).toBeInTheDocument()
  })

  it('exchanges the code for tokens and resets', async () => {
    render(<PkceFlow />)
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByText(/Generate PKCE & Continue/))
    await screen.findByText('I have the code')
    fireEvent.click(screen.getByText('I have the code'))

    fireEvent.change(screen.getByPlaceholderText('Paste code from callback'), {
      target: { value: 'code-x' },
    })
    fireEvent.click(screen.getByText('Exchange Code'))
    await screen.findByText(/Tokens obtained via PKCE/)
    expect(mockApi.postForm).toHaveBeenCalledWith(
      '/oauth2/token',
      expect.objectContaining({ code: 'code-x', code_verifier: 'pkce-verifier' }),
    )
    expect(mockStore.persistTokens).toHaveBeenCalled()

    fireEvent.click(screen.getByText('Start Over'))
    expect(screen.getByText(/PKCE \(Proof Key for Code Exchange\)/)).toBeInTheDocument()
  })

  it('surfaces an exchange error', async () => {
    mockApi.postForm.mockRejectedValueOnce(new Error('pkce boom'))
    render(<PkceFlow />)
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByText(/Generate PKCE & Continue/))
    await screen.findByText('I have the code')
    fireEvent.click(screen.getByText('I have the code'))
    fireEvent.change(screen.getByPlaceholderText('Paste code from callback'), {
      target: { value: 'code-x' },
    })
    fireEvent.click(screen.getByText('Exchange Code'))
    await screen.findByText('pkce boom')
  })

  it('sends and preserves resource for bound PKCE flows', async () => {
    render(<PkceFlow />)
    await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })
    fireEvent.change(screen.getByLabelText('Resource Server (optional)'), {
      target: { value: 'https://mcp.example.com/mcp' },
    })
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByText(/Generate PKCE & Continue/))
    await screen.findByText('Open in Browser')

    const authorizeLink = screen.getByRole('link', { name: /Open in Browser/ })
    expect(authorizeLink.getAttribute('href')).toContain(
      `resource=${encodeURIComponent('https://mcp.example.com/mcp')}`,
    )
    expect(mockStore.setResource).toHaveBeenCalledWith('https://mcp.example.com/mcp')
    expect(JSON.parse(sessionStorage.getItem('pg_tx') ?? '{}').resource).toBe(
      'https://mcp.example.com/mcp',
    )

    fireEvent.click(screen.getByText('I have the code'))
    fireEvent.change(screen.getByPlaceholderText('Paste code from callback'), {
      target: { value: 'code-x' },
    })
    fireEvent.click(screen.getByText('Exchange Code'))
    await screen.findByText(/Tokens obtained via PKCE/)
    expect(mockApi.postForm).toHaveBeenCalledWith(
      '/oauth2/token',
      expect.objectContaining({ resource: 'https://mcp.example.com/mcp' }),
    )
  })

  it('omits resource when no Resource Server is selected', async () => {
    render(<PkceFlow />)
    await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByText(/Generate PKCE & Continue/))
    await screen.findByText('I have the code')
    fireEvent.click(screen.getByText('I have the code'))
    fireEvent.change(screen.getByPlaceholderText('Paste code from callback'), {
      target: { value: 'code-x' },
    })
    fireEvent.click(screen.getByText('Exchange Code'))
    await screen.findByText(/Tokens obtained via PKCE/)
    expect(mockApi.postForm.mock.calls[0][1]).not.toHaveProperty('resource')
  })
})
