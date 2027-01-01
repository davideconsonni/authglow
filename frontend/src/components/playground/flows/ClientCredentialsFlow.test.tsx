// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ClientCredentialsFlow } from './ClientCredentialsFlow'

const mockStore = vi.hoisted(() => ({
  clientId: 'cc-client',
  clientSecret: 'cc-secret',
  scopes: 'read write',
  resource: '',
  accessToken: '',
  refreshToken: '',
  apiKey: '',
  setClientId: vi.fn(),
  setClientSecret: vi.fn(),
  setScopes: vi.fn(),
  setResource: vi.fn(),
  setAccessToken: vi.fn(),
  setRefreshToken: vi.fn(),
  setApiKey: vi.fn(),
  persistTokens: vi.fn(),
}))

vi.mock('../../../stores/playgroundStore', () => ({ usePlaygroundStore: () => mockStore }))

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

beforeEach(() => {
  vi.clearAllMocks()
  mockStore.resource = ''
  mockApi.get.mockImplementation((url: string) =>
    url === '/api/resource-servers' ? Promise.resolve(RESOURCE_SERVERS) : Promise.resolve({ scopes: [] }),
  )
  mockApi.postForm.mockResolvedValue({ access_token: 'at-cc' })
})

describe('ClientCredentialsFlow', () => {
  it('requests a token with Basic auth and resets', async () => {
    render(<ClientCredentialsFlow />)
    expect(screen.getByText('Client ID *')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Next'))
    expect(screen.getByText('grant_type=client_credentials')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Request Token/ }))
    await screen.findByText(/Access token obtained/)
    expect(mockApi.postForm).toHaveBeenCalledWith(
      '/oauth2/token',
      { grant_type: 'client_credentials', scope: 'read write' },
      { headers: { Authorization: `Basic ${btoa('cc-client:cc-secret')}` } },
    )
    expect(mockStore.setAccessToken).toHaveBeenCalledWith('at-cc')

    fireEvent.click(screen.getByText('Start Over'))
    expect(screen.getByText('Client ID *')).toBeInTheDocument()
  })

  it('surfaces a request error', async () => {
    mockApi.postForm.mockRejectedValueOnce(new Error('cc boom'))
    render(<ClientCredentialsFlow />)
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByRole('button', { name: /Request Token/ }))
    await screen.findByText('cc boom')
  })

  it('sends resource for a bound client_credentials request', async () => {
    render(<ClientCredentialsFlow />)
    await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })
    fireEvent.change(screen.getByLabelText('Resource Server (optional)'), {
      target: { value: 'https://mcp.example.com/mcp' },
    })
    fireEvent.click(screen.getByText('Next'))
    expect(screen.getByText('resource=https://mcp.example.com/mcp')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Request Token/ }))
    await screen.findByText(/Access token obtained/)
    expect(mockApi.postForm).toHaveBeenCalledWith(
      '/oauth2/token',
      expect.objectContaining({ resource: 'https://mcp.example.com/mcp' }),
      expect.anything(),
    )
    expect(mockStore.setResource).toHaveBeenCalledWith('https://mcp.example.com/mcp')
  })

  it('reports invalid_target for a denied bound grant', async () => {
    mockApi.postForm.mockRejectedValueOnce(
      Object.assign(new Error('bad target'), {
        status: 400,
        data: { error: 'invalid_target', error_description: 'No active client grant' },
      }),
    )
    render(<ClientCredentialsFlow />)
    await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })
    fireEvent.change(screen.getByLabelText('Resource Server (optional)'), {
      target: { value: 'https://mcp.example.com/mcp' },
    })
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByRole('button', { name: /Request Token/ }))
    const matches = await screen.findAllByText(/invalid_target/)
    expect(matches.length).toBeGreaterThan(0)
  })
})
