import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { Eye, EyeOff, Loader2, LogIn, Shield, ArrowLeft } from 'lucide-react'
import { Banner } from '../components/shared/Banner'
import { ThemeSwitcher } from '../components/shared/ThemeSwitcher'
import { DemoCredentialsCard } from '../components/shared/DemoCredentialsCard'
import { FederationLoginButtons } from '../components/auth/FederationLoginButtons'
import { PasskeyLoginButton } from '../components/auth/PasskeyLoginButton'
import { BrandWordmark } from '../components/brand/BrandWordmark'
import { brandingStyle } from '../lib/clientBranding'
import { ROUTES } from '../lib/constants'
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
  resourceValues?: string[]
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
  resourceValues = [],
}: AuthorizeLoginCardProps) {
  const [showPassword, setShowPassword] = useState(false)
  const query = typeof window !== 'undefined' ? window.location.search : ''

  return (
    <>
      <style>{NEUTRAL_CSS}</style>
      <div className="authglow-authorize" style={brandingStyle(displayBranding)}>
        <div className="absolute right-4 top-4 z-20">
          <ThemeSwitcher size="sm" />
        </div>
        <div className="login-card">
          <Link to={ROUTES.AUTH.LOGIN} className="login-back">
            <ArrowLeft size={14} aria-hidden="true" />
            Back to sign in
          </Link>

          <p className="login-step">Step 2 of 2 — verify your identity</p>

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
                <Shield size={28} aria-hidden="true" />
              </div>
            )}
          </div>

          <h1 className="login-title">Sign in to <BrandWordmark /></h1>
          <p className="login-subtitle">
            <span className="login-app-name">{displayName}</span> wants to access your account.
          </p>
          {displayDescription && (
            <p className="login-app-desc">{displayDescription}</p>
          )}

          {error && !error.includes('client_id') && (
            <div className="mb-4">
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
                <DemoCredentialsCard
                  email={meta.demo_user_email}
                  password={meta.demo_user_password}
                  onFill={() => {
                    setEmail(meta.demo_user_email || '')
                    setPassword(meta.demo_user_password || '')
                  }}
                />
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
                      placeholder="you@example.com"
                      autoFocus
                      autoComplete="email"
                      required
                      className="login-input"
                    />
                  </div>

                  <div className="login-field">
                    <div className="login-field-head">
                      <label htmlFor="oauth-password" className="login-label">Password</label>
                      <Link to={`${ROUTES.AUTH.FORGOT_PASSWORD}${query}`} className="login-link">
                        Forgot password?
                      </Link>
                    </div>
                    <div className="login-password-wrap">
                      <input
                        id="oauth-password"
                        type={showPassword ? 'text' : 'password'}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="Enter your password"
                        autoComplete="current-password"
                        required
                        className="login-input login-input-password"
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword((visible) => !visible)}
                        aria-label={showPassword ? 'Hide password' : 'Show password'}
                        aria-pressed={showPassword}
                        className="login-password-toggle"
                      >
                        {showPassword ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
                      </button>
                    </div>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={loading || !email || !password}
                  aria-busy={loading}
                  className="login-btn"
                >
                  {loading ? (
                    <Loader2 size={16} className="login-spin" aria-hidden="true" />
                  ) : (
                    <LogIn size={16} aria-hidden="true" />
                  )}
                  {loading ? 'Signing in...' : 'Sign in and continue'}
                </button>
              </form>
            </>
          )}

          <div className="login-actions">
            <Link to={`${ROUTES.AUTH.REGISTER}${query}`} className="login-link">
              Create an account
            </Link>
          </div>

          <div className="mt-5 border-t border-surface-2 pt-4">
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
              ...(resourceValues.length ? { resource: resourceValues } : {}),
            }}
          />
        </div>
      </div>
    </>
  )
}
