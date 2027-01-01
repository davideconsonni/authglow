import { useState, useEffect } from 'react'
import { Shield } from 'lucide-react'
import { api } from '../../lib/api'
import { API_URL } from '../../lib/constants'

interface FedProvider {
  id: string
  label: string
  description?: string | null
  icon_uri?: string | null
  logo_uri?: string | null
}

interface OAuth2Context {
  client_id: string
  oauth_redirect_uri: string
  scope: string
  app_state: string
  code_challenge: string
  code_challenge_method: string
  response_type: string
  oidc_nonce: string
  resource?: string | string[]
}

interface FederationLoginButtonsProps {
  oauth2Context?: OAuth2Context
  context?: 'dashboard' | 'oauth2'
}

export function FederationLoginButtons({ oauth2Context, context }: FederationLoginButtonsProps) {
  const [providers, setProviders] = useState<FedProvider[]>([])
  const [failed, setFailed] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let cancelled = false
    const params = context ? `?context=${context}` : ''
    setFailed(false)
    api.get<FedProvider[]>(`/api/federation/providers${params}`)
      .then((data) => {
        if (!cancelled) setProviders(Array.isArray(data) ? data : [])
      })
      .catch(() => {
        if (!cancelled) setFailed(true)
      })
    return () => { cancelled = true }
  }, [context, reloadKey])

  if (failed) {
    return (
      <div className="mt-6 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-surface-2 px-3 py-2 text-xs text-text-secondary">
        <span>Other sign-in providers could not be loaded.</span>
        <button
          type="button"
          onClick={() => setReloadKey((value) => value + 1)}
          className="inline-flex min-h-11 items-center rounded-lg px-2 font-medium text-brand-accent underline-offset-4 hover:underline"
        >
          Try again
        </button>
      </div>
    )
  }

  if (providers.length === 0) return null

  const buildLoginUrl = (providerId: string) => {
    const params = new URLSearchParams()
    params.set('redirect_uri', window.location.origin + window.location.pathname)
    if (oauth2Context) {
      params.set('client_id', oauth2Context.client_id)
      params.set('oauth_redirect_uri', oauth2Context.oauth_redirect_uri)
      params.set('scope', oauth2Context.scope)
      if (oauth2Context.app_state) params.set('app_state', oauth2Context.app_state)
      if (oauth2Context.code_challenge) params.set('code_challenge', oauth2Context.code_challenge)
      if (oauth2Context.code_challenge_method) params.set('code_challenge_method', oauth2Context.code_challenge_method)
      if (oauth2Context.response_type) params.set('response_type', oauth2Context.response_type)
      if (oauth2Context.oidc_nonce) params.set('oidc_nonce', oauth2Context.oidc_nonce)
      if (oauth2Context.resource) {
        const resources = Array.isArray(oauth2Context.resource)
          ? oauth2Context.resource
          : [oauth2Context.resource]
        for (const resource of resources) {
          if (resource) params.append('resource', resource)
        }
      }
    }
    return `${API_URL}/api/federation/login/${providerId}?${params.toString()}`
  }

  return (
    <div className="mt-6">
      <div className="mb-4 flex items-center gap-3">
        <span className="h-px flex-1 bg-surface-2" />
        <span className="whitespace-nowrap text-xs text-text-secondary">or continue with</span>
        <span className="h-px flex-1 bg-surface-2" />
      </div>
      <div className="space-y-2">
        {providers.map((p) => (
          <a
            key={p.id}
            href={buildLoginUrl(p.id)}
            data-testid={`fed-provider-${p.id}`}
            className="flex min-h-11 w-full items-center justify-center gap-2 rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm font-medium text-text-secondary transition-colors hover:border-brand-accent/50 hover:bg-surface-2 hover:text-text-primary"
          >
            {p.icon_uri ? (
              <img src={p.icon_uri} alt="" className="h-[18px] w-[18px] rounded object-contain" onError={(e) => { (e.target as HTMLImageElement).style.display = 'none' }} />
            ) : (
              <Shield size={16} aria-hidden="true" />
            )}
            {p.label}
          </a>
        ))}
      </div>
    </div>
  )
}
