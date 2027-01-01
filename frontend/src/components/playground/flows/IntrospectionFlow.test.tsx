// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { IntrospectionFlow } from './IntrospectionFlow'

const mockStore = vi.hoisted(() => ({
  accessToken: 'header.payload.sig',
  clientId: 'introspect-client',
  clientSecret: 'introspect-secret',
  refreshToken: '',
  apiKey: '',
  resource: '',
  setAccessToken: vi.fn(),
  setClientId: vi.fn(),
  setClientSecret: vi.fn(),
  setRefreshToken: vi.fn(),
  setApiKey: vi.fn(),
  setResource: vi.fn(),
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
    introspection_client_id: 'introspect-client-linked',
    is_active: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  {
    resource_server_id: 'rs-2',
    name: 'JWKS only API',
    resource_uri: 'https://api.example.com/jwks-only',
    kind: 'api',
    client_access_policy: 'restricted',
    allowed_scopes: [{ name: 'api:read', description: 'Read' }],
    introspection_client_id: null,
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

vi.mock('../../../lib/jwt', () => ({
  decodeJwt: vi.fn(() => ({ header: { alg: 'RS256' }, payload: { sub: 'u-1' } })),
}))

vi.mock('../../shared/JwtRibbon', () => ({ JwtRibbon: () => <div data-testid="jwt-ribbon" /> }))

beforeEach(() => {
  vi.clearAllMocks()
  mockStore.accessToken = 'header.payload.sig'
  mockStore.clientId = 'introspect-client'
  mockStore.clientSecret = 'introspect-secret'
  mockStore.resource = ''
  mockApi.get.mockResolvedValue(RESOURCE_SERVERS)
  mockApi.postForm.mockResolvedValue({ active: true })
})

describe('IntrospectionFlow', () => {
  it('shows the auto-fill hint and the decoded claims', () => {
    render(<IntrospectionFlow />)
    expect(screen.getByText(/Access token auto-filled from previous flow./)).toBeInTheDocument()
    expect(screen.getByText('Decoded Claims')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Decoded Claims'))
    expect(screen.queryByTestId('jwt-ribbon')).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Decoded Claims'))
    expect(screen.getByTestId('jwt-ribbon')).toBeInTheDocument()
  })

  it('introspects a token and resets', async () => {
    render(<IntrospectionFlow />)
    fireEvent.click(screen.getByText('Next'))
    expect(screen.getByText(/Client authentication via Basic Auth header/)).toBeInTheDocument()
    fireEvent.click(screen.getByTestId('introspect-btn'))
    await screen.findByText('true')
    expect(mockApi.postForm).toHaveBeenCalledWith(
      '/oauth2/introspect',
      { token: 'header.payload.sig' },
      { headers: { Authorization: `Basic ${btoa('introspect-client:introspect-secret')}` } },
    )

    fireEvent.click(screen.getByText('Introspect Another Token'))
    expect(screen.getByText(/Token introspection/)).toBeInTheDocument()
  })

  it('passes the token_type_hint when selected', async () => {
    render(<IntrospectionFlow />)
    fireEvent.change(screen.getByLabelText('Token Type Hint'), {
      target: { value: 'refresh_token' },
    })
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByTestId('introspect-btn'))
    await screen.findByText('true')
    expect(mockApi.postForm).toHaveBeenCalledWith(
      '/oauth2/introspect',
      { token: 'header.payload.sig', token_type_hint: 'refresh_token' },
      expect.anything(),
    )
  })

  it('surfaces an introspection error', async () => {
    mockApi.postForm.mockRejectedValueOnce(new Error('introspect boom'))
    render(<IntrospectionFlow />)
    fireEvent.click(screen.getByText('Next'))
    fireEvent.click(screen.getByTestId('introspect-btn'))
    await screen.findByText('introspect boom')
  })

  it('shows resource context and the linked confidential client', async () => {
    render(<IntrospectionFlow />)
    await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })
    fireEvent.change(screen.getByLabelText('Resource Server (optional)'), {
      target: { value: 'https://mcp.example.com/mcp' },
    })

    expect(screen.getByTestId('introspection-resource-context')).toHaveTextContent(
      'Example MCP Server',
    )
    expect(screen.getByTestId('introspection-linked-client')).toHaveTextContent(
      'introspect-client-linked',
    )

    fireEvent.click(screen.getByTestId('use-linked-introspection-client'))

    fireEvent.click(screen.getByText('Next'))
    expect(screen.getByLabelText('Client ID')).toHaveValue('introspect-client-linked')
    expect(screen.getByTestId('introspection-resource-context')).toBeInTheDocument()
    fireEvent.click(screen.getByTestId('introspect-btn'))
    await screen.findByText('true')
    expect(mockApi.postForm).toHaveBeenCalledWith(
      '/oauth2/introspect',
      { token: 'header.payload.sig' },
      {
        headers: {
          Authorization: `Basic ${btoa('introspect-client-linked:introspect-secret')}`,
        },
      },
    )
    expect(mockStore.setResource).toHaveBeenCalledWith('https://mcp.example.com/mcp')
  })

  it('notes when the selected Resource Server has no linked introspection client', async () => {
    render(<IntrospectionFlow />)
    await screen.findByRole('option', {
      name: 'JWKS only API — https://api.example.com/jwks-only',
    })
    fireEvent.change(screen.getByLabelText('Resource Server (optional)'), {
      target: { value: 'https://api.example.com/jwks-only' },
    })
    expect(screen.getByTestId('introspection-no-linked-client')).toHaveTextContent('JWKS-only')
  })

  it('supports a custom resource URI for negative testing', async () => {
    render(<IntrospectionFlow />)
    await waitFor(() =>
      expect(
        screen.getByRole('option', {
          name: 'Example MCP Server — https://mcp.example.com/mcp',
        }),
      ).toBeInTheDocument(),
    )
    fireEvent.change(screen.getByLabelText('Resource Server (optional)'), {
      target: { value: '__custom__' },
    })
    fireEvent.change(screen.getByLabelText('Custom resource URI'), {
      target: { value: 'https://unknown.example/mcp' },
    })
    expect(screen.getByTestId('introspection-resource-context')).toHaveTextContent('custom URI')
    expect(screen.getByTestId('introspection-resource-context')).toHaveTextContent(
      'invalid_target',
    )
  })
})
