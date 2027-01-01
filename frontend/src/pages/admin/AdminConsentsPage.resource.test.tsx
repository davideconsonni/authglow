// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { AdminConsentsPage } from './AdminConsentsPage'

const mockApi = vi.hoisted(() => ({
  post: vi.fn().mockResolvedValue({}),
  delete: vi.fn(),
}))
const mockQuery = vi.hoisted(() => ({
  data: undefined as unknown,
  isLoading: false,
  refetch: vi.fn(),
  endpoints: [] as string[],
}))

vi.mock('../../lib/api', () => ({ api: mockApi }))
vi.mock('../../hooks/useApi', () => ({
  useApiQuery: (_key: unknown, endpoint: string) => {
    mockQuery.endpoints.push(endpoint)
    return { data: mockQuery.data, refetch: mockQuery.refetch, isLoading: mockQuery.isLoading }
  },
}))
vi.mock('../../hooks/useDocumentTitle', () => ({ useDocumentTitle: vi.fn() }))
vi.mock('../../stores/toastStore', () => ({ notify: { success: vi.fn(), error: vi.fn() } }))

beforeEach(() => {
  vi.clearAllMocks()
  mockQuery.data = []
  mockQuery.endpoints = []
})

describe('AdminConsentsPage resource awareness', () => {
  it('displays resource server name and URI for bound consent rows', () => {
    mockQuery.data = [
      {
        consent_id: 'c-bound',
        user_email: 'user@example.com',
        client_name: 'MCP Client',
        scopes: ['mcp:tools'],
        granted_at: '2026-01-01T00:00:00Z',
        revoked: false,
        revoked_at: null,
        resource_server_id: 'rs-1',
        resource_server_name: 'MCP Server',
        resource_uri: 'https://mcp.example.com/mcp',
      },
      {
        consent_id: 'c-legacy',
        user_email: 'legacy@example.com',
        client_name: 'Legacy App',
        scopes: ['read'],
        granted_at: '2026-01-02T00:00:00Z',
        revoked: false,
        revoked_at: null,
      },
    ]
    render(<AdminConsentsPage />)
    expect(screen.getByText('MCP Server')).toBeInTheDocument()
    expect(screen.getByText('https://mcp.example.com/mcp')).toBeInTheDocument()
    expect(screen.getByText('Legacy App')).toBeInTheDocument()
  })

  it('sends the resource filter to the admin list endpoint', () => {
    render(<AdminConsentsPage />)
    fireEvent.change(screen.getByPlaceholderText('Filter by resource server...'), {
      target: { value: 'MCP Server' },
    })
    expect(mockQuery.endpoints.some((e) => e.includes('resource=MCP'))).toBe(true)
  })
})
