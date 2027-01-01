// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { ResourceServerPicker } from './ResourceServerPicker'
import type { ResourceServer } from '../../types/resourceServer'

const mockApi = vi.hoisted(() => ({
  get: vi.fn(),
}))
vi.mock('../../lib/api', () => ({ api: mockApi }))

const SERVERS: ResourceServer[] = [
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
  {
    resource_server_id: 'rs-2',
    name: 'Billing API',
    resource_uri: 'https://billing.example.com/v1',
    kind: 'api',
    client_access_policy: 'restricted',
    allowed_scopes: [
      { name: 'billing:read', description: 'Read invoices' },
      { name: 'billing:write', description: 'Write invoices' },
    ],
    is_active: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
]

beforeEach(() => {
  vi.clearAllMocks()
  mockApi.get.mockResolvedValue(SERVERS)
})

describe('ResourceServerPicker', () => {
  it('lists registered Resource Servers with canonical URI and optional legacy mode', async () => {
    render(<ResourceServerPicker value="" onChange={vi.fn()} />)

    expect(screen.getByLabelText('Resource Server (optional)')).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'No resource — legacy mode' })).toBeInTheDocument()

    const option = await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })
    expect(option).toBeInTheDocument()
    expect(mockApi.get).toHaveBeenCalledWith('/api/resource-servers')
  })

  it('reports the canonical URI when a registered server is selected', async () => {
    const onChange = vi.fn()
    render(<ResourceServerPicker value="" onChange={onChange} />)
    await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })

    fireEvent.change(screen.getByLabelText('Resource Server (optional)'), {
      target: { value: 'https://mcp.example.com/mcp' },
    })
    expect(onChange).toHaveBeenCalledWith('https://mcp.example.com/mcp')
  })

  it('shows suggested scopes and can apply them', async () => {
    const onApply = vi.fn()
    render(
      <ResourceServerPicker
        value="https://billing.example.com/v1"
        onChange={vi.fn()}
        onApplySuggestedScopes={onApply}
      />,
    )

    expect(await screen.findByTestId('resource-suggested-scopes')).toHaveTextContent(
      'billing:read billing:write',
    )
    expect(screen.getByText('https://billing.example.com/v1')).toBeInTheDocument()

    fireEvent.click(screen.getByTestId('resource-apply-scopes'))
    expect(onApply).toHaveBeenCalledWith('billing:read billing:write')
  })

  it('supports a custom URI option for negative testing', async () => {
    const onChange = vi.fn()
    const { rerender } = render(<ResourceServerPicker value="" onChange={onChange} />)
    await screen.findByRole('option', {
      name: 'Example MCP Server — https://mcp.example.com/mcp',
    })

    fireEvent.change(screen.getByLabelText('Resource Server (optional)'), {
      target: { value: '__custom__' },
    })
    expect(onChange).toHaveBeenCalledWith('')

    const input = screen.getByLabelText('Custom resource URI')
    fireEvent.change(input, { target: { value: 'https://evil.example/mcp' } })
    expect(onChange).toHaveBeenLastCalledWith('https://evil.example/mcp')

    rerender(
      <ResourceServerPicker value="https://evil.example/mcp" onChange={onChange} />,
    )
    await waitFor(() => {
      expect(screen.getByLabelText('Custom resource URI')).toHaveValue('https://evil.example/mcp')
    })
    expect(screen.getByTestId('resource-custom-context')).toHaveTextContent(
      'https://evil.example/mcp',
    )
  })
})
