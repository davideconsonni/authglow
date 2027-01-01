// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../lib/api', () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
    postForm: vi.fn(),
  },
  ApiError: class extends Error {
    status: number
    data: unknown
    constructor(status: number, data: unknown) {
      super(String(data))
      this.status = status
      this.data = data
    }
  },
}))

vi.mock('../components/auth/FederationLoginButtons', () => ({
  FederationLoginButtons: () => null,
}))

vi.mock('../components/auth/PasskeyLoginButton', () => ({
  PasskeyLoginButton: () => null,
}))

vi.mock('../hooks/useAuth', () => ({
  useAuth: () => ({ isAuthenticated: false }),
}))

import { api } from '../lib/api'
import { OAuthAuthorizePage } from './OAuthAuthorizePage'

const apiGetMock = api.get as ReturnType<typeof vi.fn>
const apiPostFormMock = api.postForm as ReturnType<typeof vi.fn>

const RESOURCE = 'https://mcp.example.com/mcp'

function renderPage(route: string) {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <OAuthAuthorizePage />
    </MemoryRouter>,
  )
}

describe('OAuthAuthorizePage resource forwarding', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    apiGetMock.mockImplementation((url: string) => {
      if (url.startsWith('/api/meta')) {
        return Promise.resolve({ demo_mode: false })
      }
      return Promise.resolve({
        client_name: 'Test client',
        redirect_uri: 'https://client.example/callback',
      })
    })
  })

  it('forwards resource into the authorize form body', async () => {
    apiPostFormMock.mockImplementation((url: string) => {
      if (url === '/api/oauth2/federated-consent') {
        return Promise.resolve({ consent_required: false })
      }
      return Promise.resolve({
        consent_required: true,
        resource: { name: 'MCP Example', resource_uri: RESOURCE },
        scopes: [],
      })
    })
    renderPage(
      `/oauth2/authorize?client_id=client-1&redirect_uri=${encodeURIComponent('https://client.example/callback')}&scope=mcp:tools&response_type=code&resource=${encodeURIComponent(RESOURCE)}`,
    )

    await waitFor(() => {
      expect(screen.getByLabelText('Email')).toBeInTheDocument()
    })
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'u@example.com' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'Secret123!' } })
    fireEvent.click(screen.getByRole('button', { name: /sign in and continue/i }))

    await waitFor(() => {
      expect(apiPostFormMock).toHaveBeenCalled()
    })
    const authorizeCall = apiPostFormMock.mock.calls.find(
      ([url]) => url === '/api/oauth2/authorize',
    )
    expect(authorizeCall).toBeTruthy()
    expect(authorizeCall![1].resource).toEqual([RESOURCE])
  })

  it('forwards resource through the consent check transport', async () => {
    apiPostFormMock.mockResolvedValue({
      consent_required: true,
      session_token: 'SECRET',
      client_name: 'Test client',
      resource: { name: 'MCP Example', resource_uri: RESOURCE },
      scopes: [{ name: 'mcp:tools', description: 'Call MCP tools' }],
    })
    renderPage(
      `/oauth2/authorize?mfa_session_token=SECRET&resource=${encodeURIComponent(RESOURCE)}`,
    )

    await waitFor(() => {
      expect(apiPostFormMock).toHaveBeenCalledWith('/api/oauth2/consent/check', {
        session_token: 'SECRET',
        resource: [RESOURCE],
      })
    })
    await waitFor(() => {
      expect(screen.getByTestId('consent-resource-card')).toBeInTheDocument()
    })
  })
})
