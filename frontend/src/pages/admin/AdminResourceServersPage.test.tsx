// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AdminResourceServersPage } from './AdminResourceServersPage'

function Wrapper({ children }: { children: React.ReactNode }) {
  return <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
}

const mockApi = vi.hoisted(() => ({
  get: vi.fn().mockResolvedValue([]),
  post: vi.fn().mockResolvedValue({}),
  put: vi.fn().mockResolvedValue({}),
  delete: vi.fn().mockResolvedValue({}),
}))

const mockQueryData = vi.hoisted(() => ({
  servers: [] as Array<Record<string, unknown>>,
  grants: [] as Array<Record<string, unknown>>,
  candidates: [
    { client_id: 'introspect-client', client_name: 'Introspection Client' },
    { client_id: 'other-confidential', client_name: 'Other Confidential' },
  ] as Array<Record<string, unknown>>,
  refetch: vi.fn(),
  grantsRefetch: vi.fn(),
  isLoading: false,
}))

vi.mock('../../lib/api', () => ({ api: mockApi }))

vi.mock('../../hooks/useApi', () => ({
  useApiQuery: (key: string[]) => {
    if (key[0] === 'admin-resource-servers') {
      return {
        data: mockQueryData.servers,
        refetch: mockQueryData.refetch,
        isLoading: mockQueryData.isLoading,
      }
    }
    if (key[0] === 'resource-server-grants') {
      return {
        data: mockQueryData.grants,
        refetch: mockQueryData.grantsRefetch,
        isLoading: false,
      }
    }
    if (key[0] === 'resource-server-introspection-clients') {
      return {
        data: mockQueryData.candidates,
        refetch: vi.fn(),
        isLoading: false,
      }
    }
    return { data: undefined, refetch: vi.fn(), isLoading: false }
  },
}))

vi.mock('../../hooks/useDocumentTitle', () => ({ useDocumentTitle: vi.fn() }))
vi.mock('../../stores/toastStore', () => ({
  notify: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

function makeServer(overrides: Record<string, unknown> = {}) {
  return {
    resource_server_id: 'rs-1',
    name: 'Example MCP Server',
    description: 'MCP server',
    resource_uri: 'https://mcp.example.com/mcp',
    kind: 'mcp_server',
    client_access_policy: 'any_client',
    allowed_scopes: [
      { name: 'mcp:tools', display_name: 'MCP tools', description: 'Call MCP tools' },
    ],
    is_active: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  mockQueryData.servers = []
  mockQueryData.grants = []
  mockQueryData.candidates = [
    { client_id: 'introspect-client', client_name: 'Introspection Client' },
    { client_id: 'other-confidential', client_name: 'Other Confidential' },
  ]
  mockQueryData.isLoading = false
  mockQueryData.refetch = vi.fn()
  mockQueryData.grantsRefetch = vi.fn()
  mockApi.post.mockResolvedValue({})
  mockApi.put.mockResolvedValue({})
  mockApi.delete.mockResolvedValue({})
})

function makeGrant(overrides: Record<string, unknown> = {}) {
  return {
    grant_id: 'grant-1',
    resource_server_id: 'rs-1',
    client_id: 'mcp-client',
    scopes: ['mcp:tools'],
    allow_user_delegation: true,
    allow_client_credentials: true,
    status: 'active',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

describe('AdminResourceServersPage — list', () => {
  it('renders Resource Servers with URI, kind badge, scopes and policy', () => {
    mockQueryData.servers = [makeServer()]
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    expect(screen.getByTestId('page-title')).toHaveTextContent('Resource Servers')
    expect(screen.getByText('Example MCP Server')).toBeInTheDocument()
    expect(screen.getByText('https://mcp.example.com/mcp')).toBeInTheDocument()
    expect(screen.getByTestId('mcp-badge')).toBeInTheDocument()
    expect(screen.getByText('mcp:tools')).toBeInTheDocument()
    expect(screen.getByText('any_client')).toBeInTheDocument()
  })

  it('toggles disable/enable through lifecycle endpoints', async () => {
    const server = makeServer()
    mockQueryData.servers = [server]
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('toggle-resource-server-rs-1'))
    await waitFor(() =>
      expect(mockApi.post).toHaveBeenCalledWith('/api/resource-servers/rs-1/disable'),
    )
  })

  it('surfaces a 409 delete conflict with disable guidance', async () => {
    const { notify } = await import('../../stores/toastStore')
    mockQueryData.servers = [makeServer()]
    mockApi.delete.mockRejectedValueOnce(
      new Error(
        'Resource Server cannot be deleted while active consents reference it; disable the Resource Server instead',
      ),
    )
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('delete-resource-server-rs-1'))
    fireEvent.click(screen.getByTestId('confirm-dialog-confirm'))
    await waitFor(() => expect(notify.error).toHaveBeenCalled())
    expect(screen.getByTestId('resource-server-error').textContent).toContain('disable')
  })
})

describe('AdminResourceServersPage — client grants', () => {
  it('lists grants including revoked tombstones with scopes and flags', () => {
    mockQueryData.servers = [makeServer()]
    mockQueryData.grants = [
      makeGrant(),
      makeGrant({
        grant_id: 'grant-2',
        client_id: 'revoked-client',
        status: 'revoked',
        allow_client_credentials: false,
        revoked_reason: 'compromised',
      }),
    ]
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('grants-resource-server-rs-1'))

    expect(screen.getByTestId('resource-server-grants-panel')).toBeInTheDocument()
    const rows = screen.getAllByTestId('client-grant-row')
    expect(rows).toHaveLength(2)
    expect(screen.getByText('mcp-client')).toBeInTheDocument()
    expect(screen.getByText('revoked-client')).toBeInTheDocument()
    expect(screen.getByTestId('grant-status-mcp-client')).toHaveTextContent('active')
    expect(screen.getByTestId('grant-status-revoked-client')).toHaveTextContent('revoked')
    expect(screen.getByText('compromised')).toBeInTheDocument()
    expect(screen.getAllByText('User delegation').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Client credentials').length).toBe(1)
  })

  it('adds a grant with selected scopes and flow flags', async () => {
    mockQueryData.servers = [makeServer()]
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('grants-resource-server-rs-1'))
    fireEvent.click(screen.getByTestId('add-client-grant-btn'))
    fireEvent.change(screen.getByTestId('grant-client-id-input'), {
      target: { value: 'new-client' },
    })
    fireEvent.click(screen.getByTestId('grant-scope-mcp:tools'))
    fireEvent.click(screen.getByTestId('grant-allow-client-credentials'))
    fireEvent.click(screen.getByTestId('save-grant'))

    await waitFor(() => expect(mockApi.post).toHaveBeenCalled())
    expect(mockApi.post).toHaveBeenCalledWith('/api/resource-servers/rs-1/client-grants', {
      client_id: 'new-client',
      scopes: ['mcp:tools'],
      allow_user_delegation: true,
      allow_client_credentials: true,
    })
    await waitFor(() => expect(mockQueryData.grantsRefetch).toHaveBeenCalled())
  })

  it('re-grants a revoked tombstone through PUT with fresh scopes/flags', async () => {
    mockQueryData.servers = [makeServer()]
    mockQueryData.grants = [
      makeGrant({ client_id: 'tomb-client', status: 'revoked', allow_client_credentials: false }),
    ]
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('grants-resource-server-rs-1'))
    fireEvent.click(screen.getByTestId('edit-grant-tomb-client'))
    expect((screen.getByTestId('grant-client-id-input') as HTMLInputElement).disabled).toBe(true)
    fireEvent.click(screen.getByTestId('grant-allow-client-credentials'))
    fireEvent.click(screen.getByTestId('save-grant'))

    await waitFor(() => expect(mockApi.put).toHaveBeenCalled())
    expect(mockApi.put).toHaveBeenCalledWith(
      '/api/resource-servers/rs-1/client-grants/tomb-client',
      {
        client_id: 'tomb-client',
        scopes: ['mcp:tools'],
        allow_user_delegation: true,
        allow_client_credentials: true,
      },
    )
  })

  it('soft-revokes an active grant through DELETE', async () => {
    mockQueryData.servers = [makeServer()]
    mockQueryData.grants = [makeGrant()]
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('grants-resource-server-rs-1'))
    fireEvent.click(screen.getByTestId('revoke-grant-mcp-client'))

    await waitFor(() => expect(mockApi.delete).toHaveBeenCalled())
    expect(mockApi.delete).toHaveBeenCalledWith(
      '/api/resource-servers/rs-1/client-grants/mcp-client',
    )
    await waitFor(() => expect(mockQueryData.grantsRefetch).toHaveBeenCalled())
  })
})

describe('AdminResourceServersPage — create/edit form', () => {
  it('shows kind-dependent policy defaults and helper copy', () => {
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('create-resource-server-btn'))
    const kind = screen.getByTestId('resource-server-kind-select') as HTMLSelectElement
    const policy = screen.getByTestId('resource-server-policy-select') as HTMLSelectElement
    expect(kind.value).toBe('mcp_server')
    expect(policy.value).toBe('any_client')
    fireEvent.change(kind, { target: { value: 'api' } })
    expect(policy.value).toBe('restricted')

    const helper = screen.getByTestId('policy-helper-text').textContent ?? ''
    expect(helper).toContain('user-delegated')
    expect(helper).toContain('consent')
    expect(helper).toContain('M2M')
    expect(helper).toContain('is_active=false')
  })

  it('shows the live canonical URI preview and rejects invalid URIs', () => {
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('create-resource-server-btn'))
    const uriInput = screen.getByTestId('resource-server-uri-input')
    fireEvent.change(uriInput, { target: { value: 'HTTPS://MCP.Example.COM:443/' } })
    expect(screen.getByTestId('canonical-uri-preview').textContent).toContain(
      'https://mcp.example.com',
    )

    fireEvent.change(uriInput, { target: { value: 'https://mcp.example.com/a%2fb' } })
    expect(screen.getByTestId('canonical-uri-preview').textContent).toContain('percent-encoded')
  })

  it('creates a Resource Server with canonical URI, scopes and advanced metadata', async () => {
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('create-resource-server-btn'))
    fireEvent.change(screen.getByTestId('resource-server-name-input'), {
      target: { value: 'MCP Tools' },
    })
    fireEvent.change(screen.getByTestId('resource-server-uri-input'), {
      target: { value: 'HTTPS://MCP.Example.COM/MCP' },
    })
    fireEvent.change(screen.getByTestId('resource-server-description-input'), {
      target: { value: 'Tools server' },
    })
    fireEvent.change(screen.getByTestId('scope-name-0'), { target: { value: 'mcp:tools' } })
    fireEvent.change(screen.getByTestId('scope-display-name-0'), {
      target: { value: 'MCP tools' },
    })
    fireEvent.change(screen.getByTestId('scope-description-0'), {
      target: { value: 'Call MCP tools' },
    })
    fireEvent.click(screen.getByTestId('resource-server-advanced-toggle'))
    fireEvent.change(screen.getByTestId('resource-server-lifetime'), {
      target: { value: '900' },
    })
    fireEvent.change(screen.getByTestId('resource-server-logo-uri'), {
      target: { value: 'https://example.com/logo.png' },
    })
    fireEvent.click(screen.getByTestId('save-resource-server'))

    await waitFor(() => expect(mockApi.post).toHaveBeenCalled())
    const [url, payload] = mockApi.post.mock.calls[0]
    expect(url).toBe('/api/resource-servers')
    expect(payload).toMatchObject({
      name: 'MCP Tools',
      resource_uri: 'https://mcp.example.com/MCP',
      kind: 'mcp_server',
      client_access_policy: 'any_client',
      access_token_lifetime: 900,
      logo_uri: 'https://example.com/logo.png',
      allowed_scopes: [
        { name: 'mcp:tools', display_name: 'MCP tools', description: 'Call MCP tools' },
      ],
    })
  })

  it('edits mutable fields without changing resource_uri', async () => {
    mockQueryData.servers = [makeServer()]
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('edit-resource-server-rs-1'))
    const uriInput = screen.getByTestId('resource-server-uri-input') as HTMLInputElement
    expect(uriInput.disabled).toBe(true)
    fireEvent.change(screen.getByTestId('resource-server-name-input'), {
      target: { value: 'Renamed Server' },
    })
    fireEvent.click(screen.getByTestId('save-resource-server'))

    await waitFor(() => expect(mockApi.put).toHaveBeenCalled())
    const [url, payload] = mockApi.put.mock.calls[0]
    expect(url).toBe('/api/resource-servers/rs-1')
    expect(payload.name).toBe('Renamed Server')
    expect(payload).not.toHaveProperty('resource_uri')
  })

  it('shows JWKS-only mode, lists active confidential clients and links one', async () => {
    mockQueryData.servers = [makeServer()]
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('edit-resource-server-rs-1'))
    fireEvent.click(screen.getByTestId('resource-server-advanced-toggle'))
    expect(screen.getByTestId('jwks-only-note').textContent).toContain('JWKS-only')
    const select = screen.getByTestId(
      'resource-server-introspection-client-select',
    ) as HTMLSelectElement
    expect(screen.getByText(/Introspection Client/)).toBeInTheDocument()
    fireEvent.change(select, { target: { value: 'introspect-client' } })
    fireEvent.click(screen.getByTestId('link-introspection-client'))
    await waitFor(() =>
      expect(mockApi.post).toHaveBeenCalledWith(
        '/api/resource-servers/rs-1/introspection-client',
        { client_id: 'introspect-client' },
      ),
    )
    await waitFor(() => expect(mockQueryData.refetch).toHaveBeenCalled())
  })

  it('creates a dedicated introspection client and shows its secret once', async () => {
    mockQueryData.servers = [makeServer()]
    mockApi.post.mockResolvedValueOnce({
      resource_server_id: 'rs-1',
      introspection_client_id: 'dedicated-client',
      client_id: 'dedicated-client',
      client_name: 'Dedicated Introspection',
      client_secret: 'one-time-secret',
    })
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('edit-resource-server-rs-1'))
    fireEvent.click(screen.getByTestId('resource-server-advanced-toggle'))
    fireEvent.change(screen.getByTestId('introspection-client-name-input'), {
      target: { value: 'Dedicated Introspection' },
    })
    fireEvent.click(screen.getByTestId('create-dedicated-introspection-client'))

    await waitFor(() =>
      expect(mockApi.post).toHaveBeenCalledWith(
        '/api/resource-servers/rs-1/introspection-client',
        { create_dedicated: true, client_name: 'Dedicated Introspection' },
      ),
    )
    expect(screen.getByTestId('introspection-secret-banner')).toBeInTheDocument()
    expect(screen.getByTestId('introspection-client-secret').textContent).toBe('one-time-secret')
  })

  it('unlinks the introspection client', async () => {
    mockQueryData.servers = [makeServer({ introspection_client_id: 'introspect-client' })]
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('edit-resource-server-rs-1'))
    fireEvent.click(screen.getByTestId('resource-server-advanced-toggle'))
    expect(screen.getByTestId('linked-introspection-client').textContent).toBe(
      'introspect-client',
    )
    fireEvent.click(screen.getByTestId('unlink-introspection-client'))
    await waitFor(() =>
      expect(mockApi.delete).toHaveBeenCalledWith(
        '/api/resource-servers/rs-1/introspection-client',
      ),
    )
    await waitFor(() => expect(mockQueryData.refetch).toHaveBeenCalled())
  })

  it('surfaces a 409 URI reservation error in the form', async () => {
    const { notify } = await import('../../stores/toastStore')
    mockApi.post.mockRejectedValueOnce(
      new Error('resource_uri_reserved: canonical resource URI is already reserved (tombstoned)'),
    )
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('create-resource-server-btn'))
    fireEvent.change(screen.getByTestId('resource-server-name-input'), {
      target: { value: 'Duplicate' },
    })
    fireEvent.change(screen.getByTestId('resource-server-uri-input'), {
      target: { value: 'https://mcp.example.com/mcp' },
    })
    fireEvent.click(screen.getByTestId('save-resource-server'))
    await waitFor(() => expect(notify.error).toHaveBeenCalled())
    const banner = screen.getByTestId('resource-server-form-error').textContent ?? ''
    expect(banner).toContain('resource_uri_reserved')
    expect(banner).toContain('tombstoned')
  })
})
