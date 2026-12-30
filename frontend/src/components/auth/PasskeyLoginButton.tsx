import { useRef, useState, type FormEvent } from 'react'
import { Fingerprint, Loader2 } from 'lucide-react'
import { startAuthentication, type PublicKeyCredentialRequestOptionsJSON } from '@simplewebauthn/browser'
import { api } from '../../lib/api'
import { formatAuthError } from '../../lib/authErrors'
import { useAuthStore } from '../../stores/authStore'
import { getSavedEmail, saveEmail } from '../../lib/loginStorage'
import { Banner } from '../../components/shared/Banner'

interface PasskeyLoginButtonProps {
  /** Safe in-app path to open after a successful passkey sign-in. */
  redirectTo?: string
}

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function PasskeyLoginButton({ redirectTo }: PasskeyLoginButtonProps) {
  const setAuthenticated = useAuthStore((s) => s.setAuthenticated)
  const fetchCurrentUser = useAuthStore((s) => s.fetchCurrentUser)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [email, setEmail] = useState(getSavedEmail())
  const [requiresEmail, setRequiresEmail] = useState(!getSavedEmail())
  const emailInputRef = useRef<HTMLInputElement>(null)

  const showError = (message: string) => {
    setError(message)
    if (requiresEmail) emailInputRef.current?.focus()
  }

  const handlePasskeyLogin = async (event?: FormEvent) => {
    event?.preventDefault()
    const trimmedEmail = email.trim()
    if (!trimmedEmail) {
      setRequiresEmail(true)
      setError('Enter your email to find your registered passkey.')
      requestAnimationFrame(() => emailInputRef.current?.focus())
      return
    }
    if (!EMAIL_PATTERN.test(trimmedEmail)) {
      setRequiresEmail(true)
      setError('Enter a valid email address.')
      requestAnimationFrame(() => emailInputRef.current?.focus())
      return
    }

    setLoading(true)
    setError('')
    try {
      const beginResp = await api.post<PublicKeyCredentialRequestOptionsJSON>('/api/passkey/auth/begin', {
        email: trimmedEmail,
      })
      const authResult = await startAuthentication({ optionsJSON: beginResp })
      const completeResp = await api.post<{ access_token: string; refresh_token?: string }>(
        '/api/passkey/auth/complete',
        {
          credential_id: authResult.id,
          client_data_json: authResult.response.clientDataJSON,
          authenticator_data: authResult.response.authenticatorData,
          signature: authResult.response.signature,
          user_handle: authResult.response.userHandle || null,
        },
      )
      if (completeResp.access_token) {
        saveEmail(trimmedEmail)
        setRequiresEmail(false)
        setAuthenticated(true)
        await fetchCurrentUser()
        if (redirectTo) {
          window.location.assign(redirectTo)
        }
      }
    } catch (err: unknown) {
      const rawMessage = err instanceof Error ? err.message : ''
      const lower = rawMessage.toLowerCase()
      if (lower.includes('name') || lower.includes('not allowed') || lower.includes('no credentials')) {
        showError('No passkey found for this device. Try another sign-in method.')
      } else {
        setRequiresEmail(true)
        showError(formatAuthError(err, "Passkey sign-in didn't work. Please try again or use another sign-in method."))
      }
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-2">
      {error && (
        <div id="passkey-error">
          <Banner variant="error" size="sm" role="alert">
            {error}
          </Banner>
        </div>
      )}
      <form onSubmit={handlePasskeyLogin} noValidate className="space-y-2">
        {requiresEmail && (
          <div className="space-y-1.5">
            <label htmlFor="passkey-email" className="block text-xs font-medium text-text-secondary">
              Email for passkey
            </label>
            <input
              ref={emailInputRef}
              id="passkey-email"
              name="email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@example.com"
              autoComplete="email"
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? 'passkey-email-help passkey-error' : 'passkey-email-help'}
              className="w-full rounded-xl border border-border-control bg-surface-1 px-4 py-3 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent"
            />
            <p id="passkey-email-help" className="text-pretty text-xs text-text-secondary">
              We use your email to find the passkey registered on this device.
            </p>
          </div>
        )}
        <button
          type="submit"
          disabled={loading}
          aria-busy={loading}
          className="btn-cta flex w-full items-center justify-center gap-2 rounded-xl border border-border-control bg-surface-1 px-4 py-3 text-sm font-medium text-text-secondary transition-colors hover:border-brand-accent hover:text-brand-accent disabled:cursor-not-allowed"
        >
          {loading ? (
            <Loader2 size={18} className="animate-spin" aria-hidden="true" />
          ) : (
            <Fingerprint size={18} aria-hidden="true" />
          )}
          {loading ? 'Checking passkey...' : 'Sign in with Passkey'}
          <span className="rounded-full bg-surface-2 px-2 py-0.5 text-xs font-semibold text-text-primary">
            Recommended
          </span>
        </button>
      </form>
      <span role="status" className="sr-only">
        {loading ? 'Checking your passkey' : ''}
      </span>
    </div>
  )
}
