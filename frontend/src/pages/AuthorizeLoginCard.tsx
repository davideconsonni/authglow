import type { FormEvent } from 'react'
import { Loader2, LogIn, Shield } from 'lucide-react'
import { Banner } from '../components/shared/Banner'
import { ThemeSwitcher } from '../components/shared/ThemeSwitcher'
import { FederationLoginButtons } from '../components/auth/FederationLoginButtons'
import { PasskeyLoginButton } from '../components/auth/PasskeyLoginButton'
import { brandingStyle } from '../lib/clientBranding'
import { NEUTRAL_CSS } from './oauthAuthorizeStyles'

interface DemoMeta {
  demo_mode?: boolean
  demo_banner_text?: string
  demo_user_email?: string
  demo_user_password?: string
}

interface AuthorizeLoginCardProps {
  displayLogo: string | null
  displayName: string
  displayDescription: string | null
  displayBranding: Record<string, unknown> | null
  error: string | null
  meta: DemoMeta
  email: string
  setEmail: (value: string) => void
  password: string
  setPassword: (value: string) => void
  loading: boolean
  onSubmit: (event: FormEvent) => void
  clientId: string
  redirectUri: string
  scope: string
  appState: string
  codeChallenge: string
  codeChallengeMethod: string
  responseType: string
  nonce: string
}

export function AuthorizeLoginCard({
  displayLogo,
  displayName,
  displayDescription,
  displayBranding,
  error,
  meta,
  email,
  setEmail,
  password,
  setPassword,
  loading,
  onSubmit,
  clientId,
  redirectUri,
  scope,
  appState,
  codeChallenge,
  codeChallengeMethod,
  responseType,
  nonce,
}: AuthorizeLoginCardProps) {
  return (
    <>
      <style>{NEUTRAL_CSS}</style>
      <div className="authglow-authorize" style={brandingStyle(displayBranding)}>
        <div className="absolute right-4 top-4 z-20">
          <ThemeSwitcher size="sm" />
        </div>
        <div className="login-card">

          <div className="login-logo-area">
            {displayLogo ? (
              <img
                src={displayLogo}
                alt={`${displayName} logo`}
                className="login-logo-img"
                onError={(e) => { (e.target as HTMLImageElement).style.display = 'none' }}
              />
            ) : (
              <div className="login-logo-icon">
                <Shield size={28} />
              </div>
            )}
          </div>

          <h1 className="login-title">Sign in to AuthGlow</h1>
          <p className="login-subtitle">
            <span className="login-app-name">{displayName}</span> wants to access your account.
          </p>
          {displayDescription && (
            <p className="login-app-desc">{displayDescription}</p>
          )}

          {error && !error.includes('client_id') && (
            <div role="alert" className="mb-4">
              <Banner variant="error">{error}</Banner>
            </div>
          )}

          {error && error.includes('client_id') ? (
            <div className="login-error-block">
              <p>{error}</p>
            </div>
          ) : (
            <>
              {meta.demo_mode && (
                <div data-testid="demo-mode-banner" className="mb-4">
                  <Banner variant="demo">
                    {meta.demo_banner_text || 'Demo environment — accounts and data are reset on every server restart.'}
                  </Banner>
                </div>
              )}
              {meta.demo_mode && meta.demo_user_email && meta.demo_user_password && (
                <div
                  data-testid="demo-credentials"
                  role="button"
                  tabIndex={0}
                  title="Click to fill credentials"
                  aria-label="Click to fill demo credentials into the sign-in form"
                  onClick={() => {
                    setEmail(meta.demo_user_email || '')
                    setPassword(meta.demo_user_password || '')
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      setEmail(meta.demo_user_email || '')
                      setPassword(meta.demo_user_password || '')
                    }
                  }}
                  className="mb-4 cursor-pointer rounded-xl border border-surface-2 bg-surface-1/50 px-4 py-3 text-sm transition-colors hover:border-brand-accent/30 hover:bg-surface-1 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-accent/30"
                >
                  <p className="mb-1 font-semibold text-text-primary">Demo credentials <span className="font-normal text-text-muted">— click to fill</span></p>
                  <p className="break-all font-mono text-xs text-text-secondary">
                    <span className="text-text-muted">Email: </span>{meta.demo_user_email}
                  </p>
                  <p className="mt-0.5 break-all font-mono text-xs text-text-secondary">
                    <span className="text-text-muted">Password: </span>{meta.demo_user_password}
                  </p>
                </div>
              )}
              <form onSubmit={onSubmit}>
                <div className="login-form-card">
                  <div className="login-field">
                    <label htmlFor="oauth-email" className="login-label">Email</label>
                    <input
                      id="oauth-email"
                      type="email"
                      value={email}
                      onChange={(e) => {
                        setEmail(e.target.value)
                      }}
                      placeholder="admin@authglow.local"
                      autoFocus
                      autoComplete="email"
                      required
                      className="login-input"
                    />
                  </div>

                  <div className="login-field">
                    <label htmlFor="oauth-password" className="login-label">Password</label>
                    <input
                      id="oauth-password"
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter your password"
                      autoComplete="current-password"
                      required
                      className="login-input"
                    />
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={loading || !email || !password}
                  className="login-btn"
                >
                  {loading ? <Loader2 size={16} className="login-spin" /> : <LogIn size={16} />}
                  Sign In & Continue
                </button>
              </form>
            </>
          )}

          <div className="mt-5 pt-4 border-t border-surface-2">
            <PasskeyLoginButton />
          </div>

          <FederationLoginButtons
            context="oauth2"
            oauth2Context={{
              client_id: clientId,
              oauth_redirect_uri: redirectUri,
              scope,
              app_state: appState,
              code_challenge: codeChallenge,
              code_challenge_method: codeChallengeMethod,
              response_type: responseType,
              oidc_nonce: nonce,
            }}
          />
        </div>
      </div>
    </>
  )
}
