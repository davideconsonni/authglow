// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { ConnectedApps } from './ConnectedApps'

const mockApi = vi.hoisted(() => ({
  delete: vi.fn().mockResolvedValue({}),
  post: vi.fn().mockResolvedValue({}),
}))
const mockQuery = vi.hoisted(() => ({
  data: undefined as unknown,
  isLoading: false,
  refetch: vi.fn(),
}))

vi.mock('../../lib/api', () => ({ api: mockApi }))
vi.mock('../../hooks/useApi', () => ({
  useApiQuery: () => ({ data: mockQuery.data, isLoading: mockQuery.isLoading, refetch: mockQuery.refetch }),
}))
vi.mock('../../stores/toastStore', () => ({ notify: { success: vi.fn(), error: vi.fn() } }))

const BOUND = {
  consent_id: 'c-bound',
  client_id: 'mcp-client',
  client_name: 'MCP Client',
  scopes: ['mcp:tools'],
  granted_at: '2026-01-01T00:00:00Z',
  revoked: false,
  revoked_at: null,
  resource_server_id: 'rs-1',
  resource_server_name: 'MCP Server',
  resource_uri: 'https://mcp.example.com/mcp',
}
const LEGACY = {
  consent_id: 'c-legacy',
  client_id: 'legacy-client',
  client_name: 'Legacy App',
  scopes: ['read'],
  granted_at: '2026-01-02T00:00:00Z',
  revoked: false,
  revoked_at: null,
}

beforeEach(() => {
  vi.clearAllMocks()
  mockQuery.data = []
  mockQuery.isLoading = false
})

describe('ConnectedApps', () => {
  it('shows resource server name/URI for bound consents and legacy clients unchanged', () => {
    mockQuery.data = [BOUND, LEGACY]
    render(<ConnectedApps />)
    expect(screen.getByText('MCP Client')).toBeInTheDocument()
    expect(screen.getByText('MCP Server')).toBeInTheDocument()
    expect(screen.getByText('https://mcp.example.com/mcp')).toBeInTheDocument()
    expect(screen.getByText('Legacy App')).toBeInTheDocument()
    expect(screen.getAllByTitle('Revoke consent')).toHaveLength(2)
  })

  it('revokes a bound consent through the user-facing endpoint', async () => {
    const { notify } = await import('../../stores/toastStore')
    mockQuery.data = [BOUND]
    render(<ConnectedApps />)
    fireEvent.click(screen.getByTitle('Revoke consent'))
    fireEvent.click(screen.getByTestId('confirm-dialog-confirm'))
    await waitFor(() => expect(mockApi.delete).toHaveBeenCalledWith('/api/oauth2/consents/c-bound'))
    expect(notify.success).toHaveBeenCalledWith('Consent revoked.')
    expect(mockQuery.refetch).toHaveBeenCalled()
  })
})
