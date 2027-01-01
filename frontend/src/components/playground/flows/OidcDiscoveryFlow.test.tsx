// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { OidcDiscoveryFlow } from './OidcDiscoveryFlow'

const mockApi = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
  postForm: vi.fn(),
}))
vi.mock('../../../lib/api', () => ({ api: mockApi }))

function notFound(path: string) {
  return Object.assign(new Error(`404 for ${path}`), { status: 404 })
}

interface DiscoveryFixture {
  issuer: string
  cimdEnabled?: boolean
  failOidc?: boolean
  failRfc?: boolean
}

function mockDiscovery({
  issuer,
  cimdEnabled = false,
  failOidc = false,
  failRfc = false,
}: DiscoveryFixture) {
  const url = new URL(issuer)
  const issuerPath = url.pathname.replace(/\/+$/, '')
  const oidcPath = `${issuerPath}/.well-known/openid-configuration`
  const rfcPath = issuerPath
    ? `/.well-known/oauth-authorization-server${issuerPath}`
    : '/.well-known/oauth-authorization-server'
  const wrongPath = issuerPath
    ? '/.well-known/oauth-authorization-server'
    : '/.well-known/oauth-authorization-server/not-configured'
  const doc = {
    issuer,
    authorization_endpoint: `${issuer}/oauth2/authorize`,
    client_id_metadata_document_supported: cimdEnabled,
  }
  mockApi.get.mockImplementation((path: string) => {
    if (path === '/api/meta') return Promise.resolve({ demo_mode: false, issuer })
    if (path === oidcPath) {
      return failOidc
        ? Promise.reject(new Error('discovery down'))
        : Promise.resolve(doc)
    }
    if (path === rfcPath) {
      return failRfc
        ? Promise.reject(new Error('rfc8414 down'))
        : Promise.resolve(doc)
    }
    if (path === wrongPath) return Promise.reject(notFound(path))
    return Promise.resolve({})
  })
  return { oidcPath, rfcPath, wrongPath }
}

beforeEach(() => {
  vi.clearAllMocks()
  mockDiscovery({ issuer: 'https://issuer.example' })
})

describe('OidcDiscoveryFlow', () => {
  it('fetches OIDC and RFC 8414 metadata and hides the CIMD flag when disabled', async () => {
    render(<OidcDiscoveryFlow />)
    expect(screen.getByText('GET /.well-known/openid-configuration')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Fetch Discovery Document'))

    expect(await screen.findByTestId('discovery-rfc8414-url')).toHaveTextContent(
      'https://issuer.example/.well-known/oauth-authorization-server',
    )
    expect(screen.getByTestId('discovery-oidc-url')).toHaveTextContent(
      'https://issuer.example/.well-known/openid-configuration',
    )
    expect(screen.queryByTestId('discovery-cimd-flag')).not.toBeInTheDocument()
    expect(mockApi.get).toHaveBeenCalledWith('/.well-known/openid-configuration')
    expect(mockApi.get).toHaveBeenCalledWith('/.well-known/oauth-authorization-server')

    fireEvent.click(screen.getByText('Fetch Again'))
    expect(screen.getByText('GET /.well-known/openid-configuration')).toBeInTheDocument()
  })

  it('displays path-aware discovery URLs and the CIMD flag when enabled', async () => {
    mockDiscovery({ issuer: 'https://auth.example.com/tenant', cimdEnabled: true })
    render(<OidcDiscoveryFlow />)
    fireEvent.click(screen.getByText('Fetch Discovery Document'))

    expect(await screen.findByTestId('discovery-oidc-url')).toHaveTextContent(
      'https://auth.example.com/tenant/.well-known/openid-configuration',
    )
    expect(screen.getByTestId('discovery-rfc8414-url')).toHaveTextContent(
      'https://auth.example.com/.well-known/oauth-authorization-server/tenant',
    )
    expect(screen.getByTestId('discovery-cimd-flag')).toHaveTextContent(
      'client_id_metadata_document_supported=true',
    )
    expect(mockApi.get).toHaveBeenCalledWith(
      '/tenant/.well-known/openid-configuration',
    )
    expect(mockApi.get).toHaveBeenCalledWith(
      '/.well-known/oauth-authorization-server/tenant',
    )
  })

  it('handles multiple issuer path segments', async () => {
    mockDiscovery({ issuer: 'https://auth.example.com/a/b' })
    render(<OidcDiscoveryFlow />)
    fireEvent.click(screen.getByText('Fetch Discovery Document'))

    expect(await screen.findByTestId('discovery-rfc8414-url')).toHaveTextContent(
      'https://auth.example.com/.well-known/oauth-authorization-server/a/b',
    )
    expect(screen.getByTestId('discovery-oidc-url')).toHaveTextContent(
      'https://auth.example.com/a/b/.well-known/openid-configuration',
    )
    expect(mockApi.get).toHaveBeenCalledWith(
      '/.well-known/oauth-authorization-server/a/b',
    )
  })

  it('lets the operator test a wrong well-known URL and shows the 404', async () => {
    const { wrongPath } = mockDiscovery({ issuer: 'https://auth.example.com/tenant' })
    render(<OidcDiscoveryFlow />)
    fireEvent.click(screen.getByText('Fetch Discovery Document'))
    fireEvent.click(await screen.findByTestId('discovery-wrong-url-btn'))

    await waitFor(() => {
      const result = screen.getByTestId('discovery-wrong-url-result')
      expect(result).toHaveTextContent(wrongPath)
      expect(result).toHaveTextContent('404')
      expect(result).toHaveTextContent('rejected as expected')
    })
  })

  it('surfaces a fetch error', async () => {
    mockDiscovery({ issuer: 'https://issuer.example', failOidc: true })
    render(<OidcDiscoveryFlow />)
    fireEvent.click(screen.getByText('Fetch Discovery Document'))
    await screen.findByText('discovery down')
  })

  it('shows the OIDC document and reports an RFC 8414 fetch failure', async () => {
    mockDiscovery({ issuer: 'https://issuer.example', failRfc: true })
    render(<OidcDiscoveryFlow />)
    fireEvent.click(screen.getByText('Fetch Discovery Document'))
    const matches = await screen.findAllByText(/rfc8414 down/)
    expect(matches.length).toBeGreaterThan(0)
    expect(screen.getByTestId('discovery-oidc-url')).toBeInTheDocument()
  })
})
