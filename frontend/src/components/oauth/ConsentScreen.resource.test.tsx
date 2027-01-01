// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('../../lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn(), postForm: vi.fn() },
}))

import { ConsentScreen } from './ConsentScreen'

const RESOURCE = {
  resource_server_id: 'rs-1',
  name: 'MCP Example',
  resource_uri: 'https://mcp.example.com/mcp',
  host: 'mcp.example.com',
  description: 'Example MCP server',
  policy_uri: 'https://mcp.example.com/privacy',
  tos_uri: 'https://mcp.example.com/terms',
  documentation_uri: 'https://mcp.example.com/docs',
}

describe('ConsentScreen resource card', () => {
  it('shows the resource card, scope descriptions and bound remember copy', () => {
    render(
      <ConsentScreen
        sessionToken="sess-1"
        clientName="MCP Client"
        clientId="https://client.example.com/app"
        redirectUri="http://localhost:3000/callback"
        scopes={[{ name: 'mcp:tools', description: 'Call MCP tools' }]}
        resource={RESOURCE}
      />,
    )
    expect(screen.getByTestId('consent-resource-card')).toBeInTheDocument()
    expect(screen.getByText('MCP Example')).toBeInTheDocument()
    expect(screen.getByText('mcp.example.com')).toBeInTheDocument()
    expect(screen.getByText('https://mcp.example.com/mcp')).toBeInTheDocument()
    expect(screen.getByText('Example MCP server')).toBeInTheDocument()
    expect(screen.getByText('Call MCP tools')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /privacy/i })).toHaveAttribute(
      'href',
      'https://mcp.example.com/privacy',
    )
    expect(screen.getByRole('link', { name: /terms/i })).toHaveAttribute(
      'href',
      'https://mcp.example.com/terms',
    )
    expect(screen.getByRole('link', { name: /documentation/i })).toHaveAttribute(
      'href',
      'https://mcp.example.com/docs',
    )
    expect(screen.getByText(/this application and this resource/i)).toBeInTheDocument()
    expect(screen.getByTestId('loopback-warning')).toHaveTextContent('localhost')
    expect(screen.getByText('client.example.com')).toBeInTheDocument()
  })

  it('falls back to a monogram when the resource has no logo', () => {
    render(
      <ConsentScreen
        sessionToken="sess-1"
        clientName="MCP Client"
        scopes={[{ name: 'mcp:tools', description: 'Call MCP tools' }]}
        resource={{ ...RESOURCE, logo_uri: null }}
      />,
    )
    expect(screen.getByText('M')).toBeInTheDocument()
  })
})
