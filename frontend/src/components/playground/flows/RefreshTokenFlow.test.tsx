// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { RefreshTokenFlow } from './RefreshTokenFlow'

const mockStore = vi.hoisted(() => ({
  refreshToken: 'rt-existing',
  clientId: 'c-1',
  clientSecret: 's-1',
  resource: '',
  accessToken: '',
  apiKey: '',
  setRefreshToken: vi.fn(),
  setClientId: vi.fn(),
  setClientSecret: vi.fn(),
  setResource: vi.fn(),
  setAccessToken: vi.fn(),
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
  mockStore.refreshToken = 'rt-existing'
  mockStore.resource = ''
  mockApi.get.mockResolvedValue(RESOURCE_SERVERS)
  mockApi.postForm.mockResolvedValue({ access_token: 'at-2', refresh_token: 'rt-2' })
})

describe('RefreshTokenFlow', () => {
  it('shows the auto-fill hint and moves to the request step', () => {
    render(<RefreshTokenFlow />)
    expect(screen.getByText('Refresh token auto-filled from previous flow.')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Next'))
    expect(screen.getByText('grant_type=refresh_token')).toBeInTheDocument()
    expect(mockStore.setRefreshToken).toHaveBeenCalledWith('rt-existing')
  })

  it('refreshes tokens with Basic auth and resets', async () => {
    render(<RefreshTokenFlow />)
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByText('Refresh Tokens'))
    await screen.findByText('New tokens obtained and auto-saved.')
    expect(mockApi.postForm).toHaveBeenCalledWith(
      '/oauth2/token',
      { grant_type: 'refresh_token', refresh_token: 'rt-existing' },
      { headers: { Authorization: `Basic ${btoa('c-1:s-1')}` } },
    )
    expect(mockStore.persistTokens).toHaveBeenCalled()
    fireEvent.click(screen.getByText('Refresh Again'))
    expect(screen.getByText('Refresh token auto-filled from previous flow.')).toBeInTheDocument()
  })

  it('shows the empty hint when no token is stored', () => {
    mockStore.refreshToken = ''
    render(<RefreshTokenFlow />)
    expect(screen.getByText('Paste the refresh token to exchange for new tokens.')).toBeInTheDocument()
  })

  it('surfaces a refresh error', async () => {
    mockApi.postForm.mockRejectedValueOnce(new Error('refresh boom'))
    render(<RefreshTokenFlow />)
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByText('Refresh Tokens'))
    await screen.findByText('refresh boom')
  })

  it('preserves a bound resource on refresh while legacy refresh omits it', async () => {
    render(<RefreshTokenFlow />)
    await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })
    fireEvent.change(screen.getByLabelText('Resource Server (optional)'), {
      target: { value: 'https://mcp.example.com/mcp' },
    })
    fireEvent.click(screen.getByText('Next'))
    expect(screen.getByText('resource=https://mcp.example.com/mcp')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Refresh Tokens'))
    await screen.findByText('New tokens obtained and auto-saved.')
    expect(mockApi.postForm).toHaveBeenCalledWith(
      '/oauth2/token',
      expect.objectContaining({
        grant_type: 'refresh_token',
        resource: 'https://mcp.example.com/mcp',
      }),
      expect.anything(),
    )
    expect(mockStore.setResource).toHaveBeenCalledWith('https://mcp.example.com/mcp')
  })

  it('keeps legacy refresh without a resource', async () => {
    render(<RefreshTokenFlow />)
    await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByText('Refresh Tokens'))
    await screen.findByText('New tokens obtained and auto-saved.')
    const body = mockApi.postForm.mock.calls[0][1]
    expect(body).not.toHaveProperty('resource')
  })
})
