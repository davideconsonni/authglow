import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Loader2, ShieldCheck } from 'lucide-react'
import { api } from '../../lib/api'
import { ROUTES } from '../../lib/constants'
import { formatAuthError } from '../../lib/authErrors'
import { generateOAuthNonce, generateOAuthState, generatePkceChallenge, generatePkceVerifier, PLAYGROUND_TRANSACTION_KEY } from '../../lib/oauthCrypto'
import { Banner } from '../../components/shared/Banner'
import { BrandWordmark } from '../../components/brand/BrandWordmark'
import { useDemoMeta } from '../../hooks/useDemoMeta'

export function LoginForm() {
  const [generalError, setGeneralError] = useState('')
  const [searchParams] = useSearchParams()
  const redirect = searchParams.get('redirect')
  const [starting, setStarting] = useState(false)
  const { meta, loaded } = useDemoMeta()

  const startLogin = async () => {
    setGeneralError('')
    setStarting(true)
    try {
      const config = await api.get<{ client_id: string; redirect_uri: string; scopes: string; authorization_endpoint: string }>(
        '/api/auth/oidc/config',
        { cache: 'no-store' },
      )
      const verifier = generatePkceVerifier()
      const state = generateOAuthState()
      const nonce = generateOAuthNonce()
      const challenge = await generatePkceChallenge(verifier)
      sessionStorage.setItem(PLAYGROUND_TRANSACTION_KEY, JSON.stringify({
        clientId: config.client_id,
        redirectUri: config.redirect_uri,
        state,
        nonce,
        codeVerifier: verifier,
        returnTo: redirect && redirect.startsWith('/') && !redirect.startsWith('//') ? redirect : ROUTES.DASHBOARD,
      }))
      const params = new URLSearchParams({
        response_type: 'code',
        client_id: config.client_id,
        redirect_uri: config.redirect_uri,
        scope: config.scopes,
        state,
        nonce,
        code_challenge: challenge,
        code_challenge_method: 'S256',
      })
      window.location.assign(`${window.location.origin}${ROUTES.OAUTH_AUTHORIZE}?${params}`)
    } catch (err: unknown) {
      setGeneralError(
        formatAuthError(err, "We couldn't start sign-in. Please try again or contact your administrator."),
      )
    } finally {
      setStarting(false)
    }
  }

  if (!loaded) {
    return (
      <div className="space-y-5" aria-hidden="true">
        <div className="min-h-11 rounded-xl bg-surface-2/60" />
        <div className="h-10 rounded-xl bg-surface-2/60" />
      </div>
    )
  }

  return (
    <div className="space-y-5">
      {generalError && (
        <Banner variant="error" role="alert">
          {generalError}
        </Banner>
      )}
      {meta.demo_mode && (
        <Banner variant="demo" data-testid="demo-mode-banner">
          {meta.demo_banner_text || 'Demo environment — accounts and data are reset on every server restart.'}
        </Banner>
      )}
      <p className="text-sm text-text-secondary">
        Step 1 of 2 — We&apos;ll take you to <BrandWordmark />&apos;s secure sign-in step, then return you
        to your app.
      </p>
      <button
        type="button"
        onClick={startLogin}
        disabled={starting}
        aria-busy={starting}
        data-testid="login-submit"
        className="btn-cta flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-cta px-4 py-3 text-sm font-semibold text-white shadow-glow-accent transition-all duration-150 hover:scale-[1.02] active:scale-[0.98] disabled:cursor-not-allowed"
      >
        {starting ? (
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
        ) : (
          <ShieldCheck className="h-4 w-4" aria-hidden="true" />
        )}
        {starting ? 'Starting secure sign-in...' : 'Sign in with AuthGlow'}
      </button>
      <span role="status" className="sr-only">
        {starting ? 'Starting secure sign-in' : ''}
      </span>
    </div>
  )
}
