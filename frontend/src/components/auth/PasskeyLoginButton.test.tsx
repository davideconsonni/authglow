// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { PasskeyLoginButton } from './PasskeyLoginButton'

const mockApi = vi.hoisted(() => ({ post: vi.fn() }))
vi.mock('../../lib/api', () => ({ api: mockApi }))

const mockAuthState = vi.hoisted(() => ({
  setAuthenticated: vi.fn(),
  fetchCurrentUser: vi.fn(),
}))
vi.mock('../../stores/authStore', () => ({
  useAuthStore: (selector?: (s: typeof mockAuthState) => unknown) =>
    selector ? selector(mockAuthState) : mockAuthState,
}))

const mockLoginStorage = vi.hoisted(() => ({
  saved: '',
  getSavedEmail: vi.fn(() => mockLoginStorage.saved),
  saveEmail: vi.fn(),
}))
vi.mock('../../lib/loginStorage', () => ({
  getSavedEmail: mockLoginStorage.getSavedEmail,
  saveEmail: mockLoginStorage.saveEmail,
}))

const mockWebauthn = vi.hoisted(() => ({ startAuthentication: vi.fn() }))
vi.mock('@simplewebauthn/browser', () => ({
  startAuthentication: mockWebauthn.startAuthentication,
}))

beforeEach(() => {
  vi.clearAllMocks()
  mockLoginStorage.saved = ''
  mockWebauthn.startAuthentication.mockResolvedValue({
    id: 'cred-1',
    response: {
      clientDataJSON: 'cd',
      authenticatorData: 'ad',
      signature: 'sig',
      userHandle: null,
    },
  })
  mockApi.post.mockImplementation(async (endpoint: string) => {
    if (endpoint === '/api/passkey/auth/begin') return { challenge: 'c' }
    return { access_token: 'at-1' }
  })
})

describe('PasskeyLoginButton', () => {
  it('shows the email field when none is saved and signs in', async () => {
    render(<PasskeyLoginButton />)
    const email = screen.getByLabelText('Email for passkey')
    fireEvent.change(email, { target: { value: 'user@example.com' } })
    fireEvent.click(screen.getByText('Sign in with Passkey'))
    await waitFor(() => expect(mockAuthState.setAuthenticated).toHaveBeenCalledWith(true))
    expect(mockLoginStorage.saveEmail).toHaveBeenCalledWith('user@example.com')
    expect(mockApi.post).toHaveBeenCalledWith('/api/passkey/auth/begin', {
      email: 'user@example.com',
    })
    expect(mockApi.post).toHaveBeenCalledWith(
      '/api/passkey/auth/complete',
      expect.objectContaining({ credential_id: 'cred-1' }),
    )
  })

  it('hides the email field when an email is saved', async () => {
    mockLoginStorage.saved = 'saved@example.com'
    render(<PasskeyLoginButton />)
    expect(screen.queryByLabelText('Email for passkey')).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Sign in with Passkey'))
    await waitFor(() =>
      expect(mockApi.post).toHaveBeenCalledWith('/api/passkey/auth/begin', {
        email: 'saved@example.com',
      }),
    )
  })

  it('maps a "name" error to a friendly message', async () => {
    mockWebauthn.startAuthentication.mockRejectedValueOnce(new Error('Unknown device name'))
    render(<PasskeyLoginButton />)
    fireEvent.change(screen.getByLabelText('Email for passkey'), {
      target: { value: 'user@example.com' },
    })
    fireEvent.click(screen.getByText('Sign in with Passkey'))
    await screen.findByText('No passkey found for this device. Try another sign-in method.')
  })

  it('maps unexpected errors to a friendly message and keeps the email field visible', async () => {
    mockWebauthn.startAuthentication.mockRejectedValueOnce(new Error('network down'))
    render(<PasskeyLoginButton />)
    fireEvent.change(screen.getByLabelText('Email for passkey'), {
      target: { value: 'user@example.com' },
    })
    fireEvent.click(screen.getByText('Sign in with Passkey'))
    await screen.findByText("We couldn't reach the server. Check your connection and try again.")
    expect(screen.getByLabelText('Email for passkey')).toHaveValue('user@example.com')
    expect(mockLoginStorage.saveEmail).not.toHaveBeenCalled()
  })

  it('validates the email inline and keeps the button enabled when empty', async () => {
    render(<PasskeyLoginButton />)
    fireEvent.click(screen.getByText('Sign in with Passkey'))
    await screen.findByText('Enter your email to find your registered passkey.')
    expect(screen.getByLabelText('Email for passkey')).toHaveAttribute('aria-invalid', 'true')
    expect(mockApi.post).not.toHaveBeenCalled()
  })
})
