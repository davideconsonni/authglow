// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { ConnectedAppsTab } from '../../pages/admin/UserDrawerTabs'

const mockApi = vi.hoisted(() => ({ post: vi.fn().mockResolvedValue({}) }))
vi.mock('../../lib/api', () => ({ api: mockApi }))
vi.mock('../../stores/toastStore', () => ({ notify: { success: vi.fn(), error: vi.fn() } }))

const BOUND = {
  consent_id: 'c-1',
  client_id: 'mcp-client',
  client_name: 'MCP Client',
  scopes: ['mcp:tools'],
  granted_at: '2026-01-01T00:00:00Z',
  expires_at: null,
  revoked: false,
  revoked_at: null,
  resource_server_id: 'rs-1',
  resource_server_name: 'MCP Server',
  resource_uri: 'https://mcp.example.com/mcp',
}

beforeEach(() => vi.clearAllMocks())

describe('ConnectedAppsTab', () => {
  it('shows the resource server name and URI and can revoke', () => {
    const onRevoke = vi.fn()
    render(<ConnectedAppsTab consents={[BOUND]} onRevoke={onRevoke} />)
    expect(screen.getByText('MCP Server')).toBeInTheDocument()
    expect(screen.getByText('https://mcp.example.com/mcp')).toBeInTheDocument()
    fireEvent.click(screen.getByTitle('Revoke consent'))
    expect(onRevoke).toHaveBeenCalledWith('c-1')
  })

  it('revokes directly via the admin endpoint when no callback is supplied', async () => {
    render(<ConnectedAppsTab consents={[BOUND]} />)
    fireEvent.click(screen.getByTitle('Revoke consent'))
    await vi.waitFor(() =>
      expect(mockApi.post).toHaveBeenCalledWith('/api/admin/oauth-consents/c-1/revoke'),
    )
  })
})
