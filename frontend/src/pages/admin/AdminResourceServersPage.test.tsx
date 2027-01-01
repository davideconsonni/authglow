// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AdminResourceServersPage } from './AdminResourceServersPage'
import { canonicalizeResourceUri } from './resourceServerConfig'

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
}))

vi.mock('../../lib/api', () => ({ api: mockApi }))

vi.mock('../../hooks/useApi', () => ({
  useApiQuery: (key: string[]) => {
    if (key[0] === 'admin-resource-servers') {
      return { data: mockQueryData.servers, refetch: mockQueryData.refetch, isLoading: false }
    }
    return { data: undefined, refetch: vi.fn(), isLoading: false }
  },
}))

vi.mock('../../hooks/useDocumentTitle', () => ({ useDocumentTitle: vi.fn() }))
vi.mock('../../stores/toastStore', () => ({
  notify: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

const sampleServer = {
  resource_server_id: 'rs-1',
  name: 'MCP Server',
  resource_uri: 'https://mcp.example.com/mcp',
  kind: 'mcp_server',
  client_access_policy: 'any_client',
  description: 'Example',
  allowed_scopes: [{ name: 'mcp:tools', display_name: 'Tools', description: 'Use tools' }],
  is_active: true,
}

describe('canonicalizeResourceUri preview', () => {
  it('matches the canonicalization vectors', () => {
    expect(canonicalizeResourceUri('HTTPS://MCP.Example.COM/MCP').canonical).toBe(
      'https://mcp.example.com/MCP',
    )
    expect(canonicalizeResourceUri('https://mcp.example.com:443/mcp').canonical).toBe(
      'https://mcp.example.com/mcp',
    )
    expect(canonicalizeResourceUri('https://mcp.example.com/').canonical).toBe(
      'https://mcp.example.com',
    )
    expect(canonicalizeResourceUri('https://mcp.example.com/a/%2e%2e/b').canonical).toBe(
      'https://mcp.example.com/b',
    )
    expect(canonicalizeResourceUri('https://mcp.example.com/a%3ab').canonical).toBe(
      'https://mcp.example.com/a%3Ab',
    )
  })

  it('rejects encoded slashes, malformed escapes and non-HTTPS', () => {
    expect(canonicalizeResourceUri('https://mcp.example.com/a%2fb').error).toBeTruthy()
    expect(canonicalizeResourceUri('https://mcp.example.com/a%5Cb').error).toBeTruthy()
    expect(canonicalizeResourceUri('https://mcp.example.com/a%2').error).toBeTruthy()
    expect(canonicalizeResourceUri('mcp.example.com').error).toBeTruthy()
    expect(canonicalizeResourceUri('http://localhost:8000/mcp').error).toBeTruthy()
    expect(canonicalizeResourceUri('http://localhost:8000/mcp', true).canonical).toBe(
      'http://localhost:8000/mcp',
    )
  })
})

describe('AdminResourceServersPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockQueryData.servers = [sampleServer]
  })

  it('lists Resource Servers with canonical URI, kind badge and policy', () => {
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    expect(screen.getAllByText('MCP Server').length).toBeGreaterThan(0)
    expect(screen.getByText('https://mcp.example.com/mcp')).toBeInTheDocument()
    expect(screen.getByTestId('mcp-badge-rs-1')).toBeInTheDocument()
    expect(screen.getByText('Any client')).toBeInTheDocument()
    expect(screen.getByText('mcp:tools')).toBeInTheDocument()
  })

  it('shows defaults and helper copy in the create form', () => {
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('create-resource-server-btn'))

    expect((screen.getByTestId('resource-kind-select') as HTMLSelectElement).value).toBe('mcp_server')
    expect((screen.getByTestId('resource-policy-select') as HTMLSelectElement).value).toBe('any_client')
    const helper = screen.getByTestId('policy-helper-copy').textContent || ''
    expect(helper).toContain('user-delegated')
    expect(helper).toContain('User consent is still required for any_client')
    expect(helper).toContain('client_access_policy=disabled')
    expect(helper).toContain('is_active=false')
    expect(helper).toContain('blocks all flows including M2M')

    fireEvent.change(screen.getByTestId('resource-kind-select'), { target: { value: 'api' } })
    expect((screen.getByTestId('resource-policy-select') as HTMLSelectElement).value).toBe('restricted')
  })

  it('shows a live canonical preview and rejects invalid URIs', async () => {
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('create-resource-server-btn'))
    fireEvent.change(screen.getByTestId('resource-uri-input'), {
      target: { value: 'HTTPS://MCP.Example.COM:443/mcp' },
    })
    expect(screen.getByTestId('resource-uri-preview').textContent).toContain(
      'https://mcp.example.com/mcp',
    )

    fireEvent.change(screen.getByTestId('resource-uri-input'), {
      target: { value: 'https://mcp.example.com/a%2Fb' },
    })
    expect(screen.getByTestId('resource-uri-preview').textContent).toContain('percent-encoded')
  })

  it('submits canonical URI, scopes and advanced metadata', async () => {
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('create-resource-server-btn'))
    fireEvent.change(screen.getByTestId('resource-name-input'), { target: { value: 'My MCP' } })
    fireEvent.change(screen.getByTestId('resource-uri-input'), {
      target: { value: 'HTTPS://MCP.Example.COM:443/mcp' },
    })
    fireEvent.change(screen.getByTestId('scope-name-input-0'), { target: { value: 'mcp:tools' } })
    fireEvent.change(screen.getByTestId('scope-display-name-input-0'), { target: { value: 'Tools' } })
    fireEvent.change(screen.getByTestId('scope-description-input-0'), {
      target: { value: 'Use MCP tools' },
    })

    fireEvent.click(screen.getByTestId('resource-server-advanced-toggle'))
    fireEvent.change(screen.getByTestId('resource-logo-uri-input'), {
      target: { value: 'https://cdn.example.com/logo.png' },
    })
    fireEvent.change(screen.getByTestId('resource-documentation-uri-input'), {
      target: { value: 'https://docs.example.com' },
    })
    fireEvent.change(screen.getByTestId('resource-policy-uri-input'), {
      target: { value: 'https://example.com/privacy' },
    })
    fireEvent.change(screen.getByTestId('resource-tos-uri-input'), {
      target: { value: 'https://example.com/terms' },
    })
    fireEvent.change(screen.getByTestId('resource-lifetime-input'), { target: { value: '600' } })

    fireEvent.click(screen.getByTestId('resource-server-save-btn'))

    await waitFor(() => expect(mockApi.post).toHaveBeenCalled())
    const [url, payload] = mockApi.post.mock.calls[0]
    expect(url).toBe('/api/resource-servers')
    expect(payload).toMatchObject({
      name: 'My MCP',
      resource_uri: 'https://mcp.example.com/mcp',
      kind: 'mcp_server',
      client_access_policy: 'any_client',
      allowed_scopes: [
        { name: 'mcp:tools', display_name: 'Tools', description: 'Use MCP tools' },
      ],
      logo_uri: 'https://cdn.example.com/logo.png',
      documentation_uri: 'https://docs.example.com',
      policy_uri: 'https://example.com/privacy',
      tos_uri: 'https://example.com/terms',
      access_token_lifetime: 600,
    })
  })

  it('makes resource_uri immutable in edit mode and surfaces 409 errors', async () => {
    mockApi.put.mockRejectedValueOnce(new Error('resource_uri_reserved: URI is reserved'))
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('edit-resource-server-btn-rs-1'))
    const uriInput = screen.getByTestId('resource-uri-input') as HTMLInputElement
    expect(uriInput.disabled).toBe(true)
    expect(uriInput.value).toBe('https://mcp.example.com/mcp')

    fireEvent.change(screen.getByTestId('resource-name-input'), { target: { value: 'Renamed' } })
    fireEvent.click(screen.getByTestId('resource-server-save-btn'))
    await waitFor(() => expect(mockApi.put).toHaveBeenCalled())
    expect(mockApi.put.mock.calls[0][0]).toBe('/api/resource-servers/rs-1')
    expect(await screen.findByTestId('resource-server-form-error')).toHaveTextContent(
      'resource_uri_reserved',
    )
  })

  it('toggles disable/enable via lifecycle endpoints', async () => {
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('toggle-resource-server-btn-rs-1'))
    await waitFor(() =>
      expect(mockApi.post).toHaveBeenCalledWith('/api/resource-servers/rs-1/disable'),
    )
    expect(mockQueryData.refetch).toHaveBeenCalled()
  })

  it('surfaces delete conflicts with guidance to disable', async () => {
    mockApi.delete.mockRejectedValueOnce(
      new Error('resource_server_in_use: active consents reference this Resource Server; disable it instead of deleting'),
    )
    render(<Wrapper><AdminResourceServersPage /></Wrapper>)
    fireEvent.click(screen.getByTestId('delete-resource-server-btn-rs-1'))
    fireEvent.click(screen.getByTestId('confirm-dialog-confirm'))
    expect(await screen.findByTestId('resource-server-page-error')).toHaveTextContent('disable')
  })
})
