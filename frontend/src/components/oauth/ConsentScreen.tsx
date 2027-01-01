import { useState } from 'react'
import { Shield, Globe, Mail, User, Lock, Key, ExternalLink, Loader2, type LucideIcon } from 'lucide-react'
import { api } from '../../lib/api'
import { ThemeSwitcher } from '../shared/ThemeSwitcher'
import { brandingStyle } from '../../lib/clientBranding'
import { BrandLogo } from '../brand/BrandLogo'

const SCOPE_ICONS: Record<string, LucideIcon> = {
  'openid': Key,
  'profile': User,
  'email': Mail,
  'offline_access': Lock,
  'default': Globe,
}

function getScopeIcon(scope: string): LucideIcon {
  const key = scope.toLowerCase()
  return SCOPE_ICONS[key] || SCOPE_ICONS.default
}

interface ConsentResource {
  resource_server_id?: string
  name: string
  resource_uri: string
  host?: string
  description?: string | null
  logo_uri?: string | null
  documentation_uri?: string | null
  policy_uri?: string | null
  tos_uri?: string | null
}

interface ConsentScreenProps {
  sessionToken?: string | null
  clientName: string
  clientDescription?: string | null
  clientLogoUri?: string | null
  clientHomepageUri?: string | null
  clientTermsUri?: string | null
  clientPrivacyUri?: string | null
  clientId?: string | null
  redirectUri?: string | null
  branding?: Record<string, unknown> | null
  scopes: Array<{ name: string; description: string; display_name?: string | null }>
  resource?: ConsentResource | null
  preview?: boolean
}

const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]', '::1'])

function hostnameOf(uri: string | null | undefined): string {
  if (!uri) return ''
  try {
    return new URL(uri).hostname
  } catch {
    return ''
  }
}

export function ConsentScreen({
  sessionToken,
  clientName,
  clientDescription,
  clientLogoUri,
  clientHomepageUri,
  clientTermsUri,
  clientPrivacyUri,
  clientId,
  redirectUri,
  branding,
  scopes,
  resource = null,
  preview = false,
}: ConsentScreenProps) {
  const [approving, setApproving] = useState(false)
  const [denying, setDenying] = useState(false)
  const [generalError, setGeneralError] = useState('')
  const [rememberConsent, setRememberConsent] = useState(false)

  let redirectOrigin = ''
  if (redirectUri) {
    try {
      redirectOrigin = new URL(redirectUri).origin
    } catch {
      redirectOrigin = redirectUri
    }
  }
  const redirectHost = hostnameOf(redirectUri) || redirectOrigin
  const isLoopbackRedirect = LOOPBACK_HOSTS.has(redirectHost.toLowerCase())
  const clientHost = clientId && clientId.startsWith('https://') ? hostnameOf(clientId) : ''
  const resourceHost = resource?.host || hostnameOf(resource?.resource_uri) || ''
  const resourceMonogram = (resource?.name || '?').trim().charAt(0).toUpperCase() || '?'

  const handleApprove = async () => {
    if (preview || !sessionToken) return
    setApproving(true)
    setGeneralError('')
    try {
      const data = await api.postForm<{ redirect_url: string }>(
        '/oauth2/consent',
        {
          session_token: sessionToken,
          approved: 'true',
          remember: String(rememberConsent),
        },
      )
      window.location.href = data.redirect_url
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : ''
      setGeneralError(message || 'Failed to approve consent.')
      setApproving(false)
    }
  }

  const handleDeny = async () => {
    if (preview || !sessionToken) return
    setDenying(true)
    setGeneralError('')
    try {
      const data = await api.postForm<{ redirect_url: string }>(
        '/oauth2/consent',
        {
          session_token: sessionToken,
          approved: 'false',
          remember: 'false',
        },
      )
      window.location.href = data.redirect_url
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : ''
      setGeneralError(message || 'Failed to deny consent.')
      setDenying(false)
    }
  }

  const hasLinks = clientHomepageUri || clientTermsUri || clientPrivacyUri

  return (
    <div
      className="authglow-consent relative flex min-h-screen items-center justify-center bg-bg-primary p-8 text-text-primary"
      style={brandingStyle(branding)}
    >
      <div className="absolute right-4 top-4 z-20">
        <ThemeSwitcher size="sm" />
      </div>

      <div className="w-full max-w-md space-y-0">
        {/* Logo */}
        <div className="text-center">
          {clientLogoUri ? (
            <img src={clientLogoUri} alt={`${clientName} logo`} className="mx-auto h-14 w-14 rounded-xl object-contain bg-surface-1 border border-surface-2"
              onError={(e) => { (e.target as HTMLImageElement).style.display = 'none' }} />
          ) : (
            <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-xl bg-surface-2 border border-surface-2 text-text-secondary">
              <Shield size={28} />
            </div>
          )}
        </div>

        {/* Header */}
        <div className="mt-4 text-center">
          <h1 className="text-lg font-bold text-text-primary">
            Authorize{' '}
            <span style={{ color: 'var(--brand-primary, var(--color-brand-accent))' }}>{clientName}</span>
          </h1>
          {clientDescription && (
            <p className="mt-2 text-sm text-text-muted">{clientDescription}</p>
          )}
        </div>

        {resource && (
          <div
            className="consent-card mt-6 border border-surface-2 p-5"
            data-testid="consent-resource-card"
          >
            <div className="flex items-start gap-3">
              {resource.logo_uri ? (
                <img
                  src={resource.logo_uri}
                  alt={`${resource.name} logo`}
                  className="h-11 w-11 shrink-0 rounded-xl object-contain border border-surface-2 bg-surface-1"
                  onError={(e) => { (e.target as HTMLImageElement).style.display = 'none' }}
                />
              ) : (
                <div
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-surface-2 bg-surface-2 text-sm font-bold text-text-secondary"
                  aria-hidden="true"
                >
                  {resourceMonogram}
                </div>
              )}
              <div className="min-w-0 flex-1">
                <p className="text-xs font-medium uppercase tracking-wider text-text-muted">
                  Resource Server
                </p>
                <p className="mt-0.5 text-sm font-semibold text-text-primary">{resource.name}</p>
                <p className="mt-0.5 break-all text-xs font-mono text-text-secondary">
                  {resourceHost}
                </p>
                {resource.description && (
                  <p className="mt-2 text-xs text-text-muted">{resource.description}</p>
                )}
              </div>
            </div>
            <details className="mt-3 rounded-xl border border-surface-2 bg-surface-2/50 p-3">
              <summary className="cursor-pointer text-xs font-medium text-text-secondary">
                Full canonical resource URI
              </summary>
              <p className="mt-2 break-all text-xs font-mono text-text-secondary">
                {resource.resource_uri}
              </p>
            </details>
            {(resource.policy_uri || resource.tos_uri || resource.documentation_uri) && (
              <div className="mt-3 flex flex-wrap gap-3">
                {resource.documentation_uri && (
                  <a href={resource.documentation_uri} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-brand-accent hover:text-brand-alt transition-colors">
                    Documentation <ExternalLink size={10} />
                  </a>
                )}
                {resource.policy_uri && (
                  <a href={resource.policy_uri} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-brand-accent hover:text-brand-alt transition-colors">
                    Privacy Policy <ExternalLink size={10} />
                  </a>
                )}
                {resource.tos_uri && (
                  <a href={resource.tos_uri} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-brand-accent hover:text-brand-alt transition-colors">
                    Terms of Service <ExternalLink size={10} />
                  </a>
                )}
              </div>
            )}
          </div>
        )}

        {/* Scope list */}
        <div className="consent-card mt-6 border border-surface-2 p-5" data-testid="consent-card">
          <p className="text-sm font-medium text-text-secondary mb-4">{clientName} is requesting access to:</p>
          <ul className="space-y-3">
            {scopes.map((scope) => {
              const Icon = getScopeIcon(scope.name)
              return (
                <li key={scope.name} className="flex items-start gap-3">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-surface-2 text-text-secondary">
                    <Icon size={16} />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-text-primary">{scope.name}</p>
                    <p className="text-xs text-text-muted">{scope.description}</p>
                  </div>
                </li>
              )
            })}
          </ul>

          {(resource || clientHost) && (
            <div className="mt-4 rounded-xl border border-surface-2 bg-surface-2/50 p-3">
              <p className="text-xs font-medium uppercase tracking-wider text-text-muted">Application</p>
              <p className="mt-1 break-all text-xs font-mono text-text-secondary">
                {clientHost || clientName}
              </p>
            </div>
          )}

          {redirectOrigin && (
            <div className="mt-4 rounded-xl border border-surface-2 bg-surface-2/50 p-3">
              <p className="text-xs font-medium uppercase tracking-wider text-text-muted">Redirect destination</p>
              <p className="mt-1 break-all text-xs font-mono text-text-secondary">{redirectOrigin}</p>
              {isLoopbackRedirect && (
                <p className="mt-2 text-xs text-semantic-warning" data-testid="loopback-warning">
                  Loopback redirect detected ({redirectHost}): only approve if this application is running on your own device.
                </p>
              )}
            </div>
          )}

          {!preview && (
            <label className="mt-4 flex items-start gap-2 text-xs text-text-secondary">
              <input
                type="checkbox"
                checked={rememberConsent}
                onChange={(event) => setRememberConsent(event.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-surface-3 accent-brand-accent"
              />
              <span>
                {resource
                  ? 'Remember this decision for this application and this resource'
                  : 'Remember this decision for future requests from this application'}
              </span>
            </label>
          )}

          {/* Branding links */}
          {hasLinks && (
            <div className="mt-4 pt-4 border-t border-surface-2">
              <p className="text-xs font-medium text-text-muted uppercase tracking-wider mb-2">Application details</p>
              <div className="flex flex-wrap gap-3">
                {clientHomepageUri && (
                  <a href={clientHomepageUri} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-brand-accent hover:text-brand-alt transition-colors">
                    Homepage <ExternalLink size={10} />
                  </a>
                )}
                {clientTermsUri && (
                  <a href={clientTermsUri} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-brand-accent hover:text-brand-alt transition-colors">
                    Terms of Service <ExternalLink size={10} />
                  </a>
                )}
                {clientPrivacyUri && (
                  <a href={clientPrivacyUri} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-brand-accent hover:text-brand-alt transition-colors">
                    Privacy Policy <ExternalLink size={10} />
                  </a>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Preview badge */}
        {preview && (
          <div className="mt-4 rounded-xl border border-surface-2 bg-surface-2/50 p-3 text-center text-xs text-text-muted">
            This is a preview of how the consent screen will appear to users. Actions are disabled.
          </div>
        )}

        {/* Error */}
        {generalError && (
          <div className="mt-4 rounded-xl border border-semantic-error/30 bg-semantic-error/10 p-3 text-sm text-semantic-error" role="alert">
            {generalError}
          </div>
        )}

        {/* Actions */}
        {!preview && (
          <div className="mt-6 flex gap-3">
            <button
              onClick={handleDeny}
              disabled={denying || approving}
              className="flex-1 flex items-center justify-center gap-2 rounded-xl border border-surface-2 px-4 py-3 text-sm font-medium text-text-secondary hover:bg-surface-2 transition-colors btn-cta disabled:cursor-not-allowed"
            >
              {denying ? <Loader2 size={16} className="animate-spin" /> : null}
              Deny
            </button>
            <button
              onClick={handleApprove}
              disabled={approving || denying}
              className="consent-approve-btn flex-1 flex items-center justify-center gap-2 px-4 py-3 text-sm font-semibold shadow-glow-accent transition-all hover:scale-[1.02] active:scale-[0.98] btn-cta disabled:cursor-not-allowed disabled:hover:scale-100"
            >
              {approving ? <Loader2 size={16} className="animate-spin" /> : null}
              Approve
            </button>
          </div>
        )}

        <p className="mt-6 flex items-center justify-center gap-1.5 text-xs text-text-muted">
          Powered by <BrandLogo decorative className="h-5 w-auto text-text-primary" />
        </p>
      </div>
    </div>
  )
}
