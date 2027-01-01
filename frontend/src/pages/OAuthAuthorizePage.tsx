import { useState, useEffect, useRef, type FormEvent } from 'react'
import { useSearchParams, useNavigate } from 'react-router-dom'
import { Loader2 } from 'lucide-react'
import { api } from '../lib/api'
import { formatAuthError } from '../lib/authErrors'
import { ROUTES } from '../lib/constants'
import { useAuth } from '../hooks/useAuth'
import { useDemoMeta } from '../hooks/useDemoMeta'
import { ConsentScreen } from '../components/oauth/ConsentScreen'
import { AuthorizeLoginCard } from './AuthorizeLoginCard'
import { NEUTRAL_CSS } from './oauthAuthorizeStyles'

interface ClientInfo {
  client_name: string
  client_description?: string
  client_logo_uri?: string | null
  client_homepage_uri?: string | null
  client_terms_uri?: string | null
  client_privacy_uri?: string | null
  redirect_uri?: string | null
  branding?: Record<string, unknown> | null
}

interface ResourceInfo {
  resource_server_id?: string
  name: string
  resource_uri: string
  host?: string
  description?: string | null
  logo_uri?: string | null
  documentation_uri?: string | null
  policy_uri?: string | null
  tos_uri?: string | null
  kind?: string
}

interface AuthorizeResponse {
  redirect_url?: string
  consent_required?: boolean
  session_token?: string
  mfa_required?: string
  password_expired?: boolean
  email?: string
  client_name?: string
  client_id?: string
  client_description?: string | null
  client_logo_uri?: string | null
  client_homepage_uri?: string | null
  client_terms_uri?: string | null
  client_privacy_uri?: string | null
  redirect_uri?: string | null
  branding?: Record<string, unknown> | null
  scopes?: Array<{ name: string; description: string; display_name?: string | null }>
  resource?: ResourceInfo | null
}

type Phase = 'loading' | 'login' | 'consent'

// Login phase follows the ACTIVE theme (the IdP's house); client branding
// (--brand-*) only overrides individual properties when configured.

export function OAuthAuthorizePage() {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const { isAuthenticated } = useAuth()
  const [phase, setPhase] = useState<Phase>('loading')
  const [clientInfo, setClientInfo] = useState<ClientInfo | null>(null)
  const [consentData, setConsentData] = useState<AuthorizeResponse | null>(null)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const { meta } = useDemoMeta()

  const clientId = searchParams.get('client_id') || ''
  const redirectUri = searchParams.get('redirect_uri') || ''
  const scope = searchParams.get('scope') || 'read'
  const state = searchParams.get('state') || ''
  const codeChallenge = searchParams.get('code_challenge') || ''
  const codeChallengeMethod = searchParams.get('code_challenge_method') || ''
  const nonce = searchParams.get('nonce') || ''
  const responseType = searchParams.get('response_type') || ''
  const prompt = searchParams.get('prompt') || ''
  const maxAge = searchParams.get('max_age') || ''
  const claims = searchParams.get('claims') || ''
  const idTokenHint = searchParams.get('id_token_hint') || ''
  const jarRequest = searchParams.get('request') || ''
  const responseMode = searchParams.get('response_mode') || ''
  const loginHint = searchParams.get('login_hint') || ''
  const acrValues = searchParams.get('acr_values') || ''
  const requestUri = searchParams.get('request_uri') || ''
  const mfaSessionToken = searchParams.get('mfa_session_token') || ''
  const resourceKey = searchParams.getAll('resource').filter(Boolean).join('\n')
  const resourceValues = resourceKey ? resourceKey.split('\n') : []

  // OIDC Core §3.1.2.1: prompt=none MUST NOT display authentication UI.
  // Auto-submit the request to the backend on mount; with a session cookie
  // it returns a code, without one it redirects with login_required (or
  // consent_required). The backend responds with a 302 to the client's
  // redirect_uri, which fetch follows (cross-origin CORS may surface as a
  // network error after the redirect has already been delivered).
  const isPromptNone = prompt.split(/\s+/).includes('none')

  const authorizeFormBody = (): Record<string, string | string[]> => {
    const body: Record<string, string | string[]> = {
      client_id: clientId,
      redirect_uri: redirectUri,
      scope,
      state,
    }
    if (resourceValues.length) body.resource = resourceValues
    if (responseType) body.response_type = responseType
    if (codeChallenge) {
      body.code_challenge = codeChallenge
      body.code_challenge_method = codeChallengeMethod || 'S256'
    }
    if (nonce) body.nonce = nonce
    if (prompt) body.prompt = prompt
    if (maxAge) body.max_age = maxAge
    if (claims) body.claims = claims
    if (idTokenHint) body.id_token_hint = idTokenHint
    if (jarRequest) body.request = jarRequest
    if (responseMode) body.response_mode = responseMode
    if (loginHint) body.login_hint = loginHint
    if (acrValues) body.acr_values = acrValues
    if (requestUri) body.request_uri = requestUri
    return body
  }

  useEffect(() => {
    if (!isPromptNone || !clientId || !redirectUri) return
    let cancelled = false
    const runSilent = async () => {
      try {
        const data = await api.postForm<AuthorizeResponse>(
          '/api/oauth2/authorize',
          authorizeFormBody(),
          { headers: { 'X-Requested-With': 'XMLHttpRequest' } },
        )
        if (cancelled) return
        if (data?.redirect_url) {
          window.location.href = data.redirect_url
        }
      } catch {
        // Backend 302 to the client's redirect_uri was followed by fetch;
        // the redirect target already received the authorization response.
      }
    }
    runSilent()
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPromptNone, clientId, redirectUri, responseType, prompt, maxAge, claims, idTokenHint, jarRequest, responseMode, loginHint, acrValues, requestUri])

  useEffect(() => {
    if (mfaSessionToken) {
      let cancelled = false
      const loadConsentAfterMfa = async () => {
        try {
          const consentCheckBody: Record<string, string | string[]> = {
            session_token: mfaSessionToken,
          }
          if (resourceKey) consentCheckBody.resource = resourceKey.split('\n')
          const data = await api.postForm<AuthorizeResponse & { consent_required?: boolean }>(
            '/api/oauth2/consent/check',
            consentCheckBody,
          )
          if (cancelled) return
          if (data.redirect_url) {
            window.location.href = data.redirect_url
          } else if (data.consent_required) {
            setConsentData({ ...data, session_token: data.session_token || mfaSessionToken })
            setPhase('consent')
          }
        } catch {
          if (!cancelled) setError('The OAuth authorization session has expired.')
          if (!cancelled) setPhase('login')
        }
      }
      loadConsentAfterMfa()
      return () => { cancelled = true }
    }
    if (!clientId || !redirectUri) {
      if (searchParams.get('fed') === '1') {
        setPhase('login')
        return
      }
      setError('Missing required parameters (client_id and redirect_uri).')
      setPhase('login')
      return
    }
    if (responseType && responseType !== 'code') {
      setError('Unsupported response_type. Only "code" is supported.')
      setPhase('login')
      return
    }

    let cancelled = false
    const fetchClientInfo = async () => {
      try {
        const info = await api.get<ClientInfo>(`/api/oauth2/authorize-info?client_id=${encodeURIComponent(clientId)}`)
        if (!cancelled) {
          setClientInfo(info)
          setPhase('login')
        }
      } catch {
        if (!cancelled) {
          setError('Invalid client_id or the application is not active.')
          setPhase('login')
        }
      }
    }
    fetchClientInfo()
    return () => { cancelled = true }
  }, [clientId, redirectUri, responseType, mfaSessionToken, searchParams, resourceKey])

  useEffect(() => {
    if (phase !== 'login') return

    let cancelled = false
    const checkFederatedSession = async () => {
      try {
        const data = await api.postForm<AuthorizeResponse & { consent_required?: boolean }>(
          '/api/oauth2/federated-consent', {}
        )
        if (!cancelled && data.consent_required) {
          setConsentData(data)
          setPhase('consent')
        }
      } catch {
        // no pending federated session — normal login flow
      }
    }
    checkFederatedSession()
    return () => { cancelled = true }
  }, [phase, clientInfo])

  const passkeyProbed = useRef(false)

  useEffect(() => {
    if (isPromptNone) return
    if (!isAuthenticated || phase !== 'login' || !clientId || !redirectUri) return
    if (passkeyProbed.current) return
    passkeyProbed.current = true

    let cancelled = false
    const completeAfterPasskey = async () => {
      try {
        const formBody = authorizeFormBody()

        const data = await api.postForm<AuthorizeResponse>('/api/oauth2/authorize', formBody, {
          headers: { 'X-Requested-With': 'XMLHttpRequest' },
        })

        if (cancelled) return
        if (data.redirect_url) {
          window.location.href = data.redirect_url
        } else if (data.consent_required) {
          setConsentData(data)
          setPhase('consent')
        }
      } catch (err: unknown) {
        if (!cancelled) {
          setError(formatAuthError(err, 'Authorization failed. Please try again.'))
        }
      }
    }
    completeAfterPasskey()
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    isAuthenticated,
    phase,
    clientId,
    redirectUri,
    scope,
    state,
    codeChallenge,
    codeChallengeMethod,
    nonce,
    responseType,
    prompt,
    maxAge,
    claims,
    idTokenHint,
    jarRequest,
    responseMode,
    loginHint,
    acrValues,
    requestUri,
    isPromptNone,
  ])

  const handleLogin = async (e: FormEvent) => {
    e.preventDefault()
    if (!email || !password) return
    setLoading(true)
    setError('')

    try {
      const formBody: Record<string, string> = {
        ...authorizeFormBody(),
        email,
        password,
      }

        const data = await api.postForm<AuthorizeResponse>('/api/oauth2/authorize', formBody, {
          headers: { 'X-Requested-With': 'XMLHttpRequest' },
        })

        if (data.redirect_url) {
        window.location.href = data.redirect_url
        return
      }
      if (data.consent_required) {
        setConsentData(data)
        setPhase('consent')
        return
      }
      if (data.mfa_required) {
        let mfaUrl = `/auth/mfa-verify?session_token=${encodeURIComponent(data.session_token || '')}&oauth=1`
        for (const resourceValue of resourceValues) {
          mfaUrl += `&resource=${encodeURIComponent(resourceValue)}`
        }
        window.location.href = mfaUrl
        return
      }
      if (data.password_expired) {
        // Forced credential rotation: route to the change-password screen.
        navigate(ROUTES.AUTH.PASSWORD_EXPIRED, { state: { email } })
        return
      }
    } catch (err: unknown) {
      setError(formatAuthError(err, 'Authorization failed. Please try again.'))
    } finally {
      setLoading(false)
    }
  }

  const displayName = consentData?.client_name || clientInfo?.client_name || 'this application'
  const displayLogo = consentData?.client_logo_uri ?? clientInfo?.client_logo_uri
  const displayDescription = consentData?.client_description ?? clientInfo?.client_description
  const displayHomepage = consentData?.client_homepage_uri ?? clientInfo?.client_homepage_uri
  const displayTerms = consentData?.client_terms_uri ?? clientInfo?.client_terms_uri
  const displayPrivacy = consentData?.client_privacy_uri ?? clientInfo?.client_privacy_uri
  const displayRedirectUri = consentData?.redirect_uri ?? redirectUri
  const displayBranding = consentData?.branding ?? clientInfo?.branding

  if ((phase === 'loading' || isPromptNone) && clientId && redirectUri) {
    return (
      <>
        <style>{NEUTRAL_CSS}</style>
        <div className="authglow-authorize">
          <div className="login-spinner" role="status" aria-label="Loading sign-in">
            <Loader2 className="login-spin" aria-hidden="true" />
          </div>
        </div>
      </>
    )
  }

  if (phase === 'consent' && consentData) {
    return (
      <ConsentScreen
        sessionToken={consentData.session_token!}
        clientName={displayName}
        clientDescription={displayDescription}
        clientLogoUri={displayLogo}
        clientHomepageUri={displayHomepage}
        clientTermsUri={displayTerms}
        clientPrivacyUri={displayPrivacy}
        redirectUri={displayRedirectUri}
        branding={displayBranding}
        scopes={consentData.scopes || []}
        clientId={consentData.client_id ?? clientId}
        resource={consentData.resource ?? null}
      />
    )
  }

  return (
    <AuthorizeLoginCard
      displayLogo={displayLogo ?? null}
      displayName={displayName}
      displayDescription={displayDescription ?? null}
      displayBranding={displayBranding ?? null}
      error={error}
      meta={meta}
      email={email}
      setEmail={setEmail}
      password={password}
      setPassword={setPassword}
      loading={loading}
      onSubmit={handleLogin}
      clientId={clientId}
      redirectUri={redirectUri}
      scope={scope}
      appState={state}
      codeChallenge={codeChallenge}
      codeChallengeMethod={codeChallengeMethod}
      responseType={responseType}
      nonce={nonce}
      resourceValues={resourceValues}
    />
  )
}
