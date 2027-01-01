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
  refetch: vi.fn(),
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
  mockQueryData.isLoading = false
  mockQueryData.refetch = vi.fn()
  mockApi.post.mockResolvedValue({})
  mockApi.put.mockResolvedValue({})
  mockApi.delete.mockResolvedValue({})
})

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
