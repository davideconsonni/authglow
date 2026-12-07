import { useState } from 'react'
import { api } from '../../lib/api'
import { notify } from '../../stores/toastStore'
import {
  friendlyError,
  type AuthMethod,
  type GrantType,
  type OAuthClient,
  type Template,
} from './oauthClientConfig'

export type OAuthClientFormModel = ReturnType<typeof useOAuthClientForm>

export function useOAuthClientForm(client: OAuthClient | null, onClose: () => void, onSaved: () => unknown) {
  const editClientId = client?.client_id ?? null

  // ----- Initial values (edit mode hydrates from the row) -----
  const brandingSource = (client?.branding as Record<string, unknown>) || {}
  const { light: initialLight, dark: initialDark, ...initialBase } = brandingSource

  const [name, setName] = useState(client?.client_name || client?.name || '')
  const [description, setDescription] = useState(client?.description || '')
  const [grantTypes, setGrantTypes] = useState<GrantType[]>((client?.grant_types || []) as GrantType[])
  const [isConfidential, setIsConfidential] = useState(client?.is_confidential ?? true)
  const [authMethod, setAuthMethod] = useState<AuthMethod>(
    client
      ? ((client.token_endpoint_auth_method as AuthMethod) ||
          (client.is_confidential ? 'client_secret_basic' : 'none'))
      : 'client_secret_basic',
  )
  const [redirectUris, setRedirectUris] = useState<string[]>(
    client ? (client.redirect_uris?.length ? client.redirect_uris : ['']) : [''],
  )
  const [allowedPostLogoutRedirectUris, setAllowedPostLogoutRedirectUris] = useState<string[]>(
    client
      ? (client.allowed_post_logout_redirect_uris?.length ? client.allowed_post_logout_redirect_uris : [''])
      : [''],
  )
  const [requirePkce, setRequirePkce] = useState(client?.require_pkce ?? false)
  const [requireConsent, setRequireConsent] = useState(client?.require_consent ?? true)
  const [homepageUri, setHomepageUri] = useState(client?.homepage_uri || '')
  const [logoUri, setLogoUri] = useState(client?.logo_uri || '')
  const [termsUri, setTermsUri] = useState(client?.terms_uri || '')
  const [privacyUri, setPrivacyUri] = useState(client?.privacy_uri || '')
  const [allowedScopes, setAllowedScopes] = useState(
    client ? ((client.scopes || client.allowed_scopes || []).join(' ') || 'openid profile email') : 'openid profile email',
  )
  const [accessTokenLifetime, setAccessTokenLifetime] = useState(client?.access_token_lifetime ?? 3600)
  const [refreshTokenLifetime, setRefreshTokenLifetime] = useState(client?.refresh_token_lifetime ?? 2592000)
  const [customCss] = useState(client?.custom_css || '')
  const [branding, setBranding] = useState<Record<string, string>>(
    client ? (initialBase as Record<string, string>) : {},
  )
  const [brandingLight, setBrandingLight] = useState<Record<string, string>>(
    client ? ((initialLight as Record<string, string>) || {}) : {},
  )
  const [brandingDark, setBrandingDark] = useState<Record<string, string>>(
    client ? ((initialDark as Record<string, string>) || {}) : {},
  )
  const [brandingMode, setBrandingMode] = useState<'base' | 'light' | 'dark'>('base')

  const [showAdvanced, setShowAdvanced] = useState(!!client)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [formErrors, setFormErrors] = useState<Record<string, string>>({})
  const [publicJwkText, setPublicJwkText] = useState(
    client?.public_jwk ? JSON.stringify(client.public_jwk, null, 2) : '',
  )
  const [publicJwkError, setPublicJwkError] = useState<string | null>(null)
  const [dpopBound, setDpopBound] = useState(client?.dpop_bound ?? false)
  const [originalGrantTypes] = useState<GrantType[]>((client?.grant_types || []) as GrantType[])
  const [originalIsConfidential] = useState(client?.is_confidential ?? true)

  // ----- Wizard state -----
  const [wizardStep, setWizardStep] = useState(1)
  const [showSuccess, setShowSuccess] = useState(false)
  const [createdClientData, setCreatedClientData] = useState<{
    client_id: string
    client_secret: string
    client_secret_jwt_key?: string | null
  } | null>(null)
  const [selectedTemplate, setSelectedTemplate] = useState<string | null>(null)

  const modeBrand = brandingMode === 'base' ? branding : brandingMode === 'light' ? brandingLight : brandingDark
  const setModeBrand = (patch: Record<string, string>) => {
    if (brandingMode === 'base') setBranding((p) => ({ ...p, ...patch }))
    else if (brandingMode === 'light') setBrandingLight((p) => ({ ...p, ...patch }))
    else setBrandingDark((p) => ({ ...p, ...patch }))
  }

  const applyTemplate = (t: Template) => {
    setSelectedTemplate(t.id)
    setGrantTypes(t.grant_types)
    setIsConfidential(t.is_confidential)
    setAuthMethod(t.auth_method)
    setRequirePkce(t.require_pkce)
    setRequireConsent(t.require_consent)
    setAccessTokenLifetime(t.access_token_lifetime)
    setRefreshTokenLifetime(t.refresh_token_lifetime)
    setRedirectUris(t.show_redirect_uris ? [''] : [])
    setAllowedPostLogoutRedirectUris(t.show_logout_uris ? [''] : [])
    setFormErrors({})
    // T.2: a template switch implies a fresh symmetric key will be
    // minted server-side, so drop any leftover JWK content.
    setPublicJwkText('')
    setPublicJwkError(null)
  }

  // Pure validation without side effects - for use in render (e.g., disabled props)
  const checkFormValid = (): boolean => {
    if (!name.trim()) return false
    if (grantTypes.length === 0) return false
    if (grantTypes.includes('authorization_code')) {
      const uris = redirectUris.map(u => u.trim()).filter(Boolean)
      if (uris.length === 0) return false
    }
    if (authMethod === 'private_key_jwt' && !publicJwkText.trim()) return false
    if (authMethod === 'private_key_jwt') {
      try { JSON.parse(publicJwkText) } catch { return false }
    }
    return true
  }

  // Full validation with side effects - for use in event handlers
  const validateForm = (): boolean => {
    const errs: Record<string, string> = {}
    if (!name.trim()) errs.name = 'Application name is required.'
    if (grantTypes.length === 0) errs.grant_types = 'Select at least one grant type.'
    if (grantTypes.includes('authorization_code')) {
      const uris = redirectUris.map(u => u.trim()).filter(Boolean)
      if (uris.length === 0) errs.redirect_uris = 'Redirect URIs are required for authorization_code.'
    }
    // T.2: ``private_key_jwt`` requires a public JWK; ``client_secret_jwt``
    // mints the symmetric key server-side (no client input needed).
    if (authMethod === 'private_key_jwt' && !publicJwkText.trim()) {
      errs.public_jwk = 'A public JWK is required for private_key_jwt clients.'
    } else if (authMethod === 'private_key_jwt') {
      try {
        JSON.parse(publicJwkText)
        setPublicJwkError(null)
      } catch {
        errs.public_jwk = 'public_jwk is not valid JSON.'
        setPublicJwkError('public_jwk is not valid JSON.')
      }
    } else {
      setPublicJwkError(null)
    }
    setFormErrors(errs)
    return Object.keys(errs).length === 0
  }

  // Step-specific validation
  const validateStep = (step: number): boolean => {
    const errs: Record<string, string> = {}
    switch (step) {
      case 1:
        if (!selectedTemplate) errs.template = 'Please select a template.'
        break
      case 2:
        if (!name.trim()) errs.name = 'Application name is required.'
        break
      case 3:
        if (grantTypes.length === 0) errs.grant_types = 'Select at least one grant type.'
        if (grantTypes.includes('authorization_code')) {
          const uris = redirectUris.map(u => u.trim()).filter(Boolean)
          if (uris.length === 0) errs.redirect_uris = 'Redirect URIs are required for authorization_code.'
        }
        if (authMethod === 'private_key_jwt' && !publicJwkText.trim()) {
          errs.public_jwk = 'A public JWK is required for private_key_jwt clients.'
        } else if (authMethod === 'private_key_jwt') {
          try {
            JSON.parse(publicJwkText)
          } catch {
            errs.public_jwk = 'public_jwk is not valid JSON.'
          }
        }
        break
      case 4:
        // All optional fields
        break
    }
    setFormErrors(errs)
    return Object.keys(errs).length === 0
  }

  const nextStep = () => {
    if (validateStep(wizardStep)) {
      setWizardStep(prev => Math.min(prev + 1, 4))
    }
  }

  const prevStep = () => {
    setWizardStep(prev => Math.max(prev - 1, 1))
  }

  const canGoNext = () => {
    switch (wizardStep) {
      case 1: return !!selectedTemplate
      case 2: return name.trim().length > 0
      case 3: return grantTypes.length > 0 && (!grantTypes.includes('authorization_code') || redirectUris.some(u => u.trim()))
      case 4: return true
      default: return false
    }
  }

  const buildPayload = () => {
    const payload: Record<string, unknown> = {
      client_name: name,
      description: description || undefined,
      grant_types: grantTypes,
      is_confidential: isConfidential,
      token_endpoint_auth_method: authMethod,
      require_pkce: isConfidential ? requirePkce : true,
      require_consent: requireConsent,
      homepage_uri: homepageUri || undefined,
      logo_uri: logoUri || undefined,
      terms_uri: termsUri || undefined,
      privacy_uri: privacyUri || undefined,
      custom_css: customCss || undefined,
      branding: (() => {
        const clean = (o: Record<string, string>) =>
          Object.fromEntries(Object.entries(o).filter(([, v]) => typeof v === 'string' && v))
        const base = clean(branding)
        const light = clean(brandingLight)
        const dark = clean(brandingDark)
        const merged: Record<string, unknown> = { ...base }
        if (Object.keys(light).length > 0) merged.light = light
        if (Object.keys(dark).length > 0) merged.dark = dark
        return Object.keys(merged).length > 0 ? merged : undefined
      })(),
      allowed_scopes: allowedScopes.trim().split(/\s+/).filter(Boolean),
      access_token_lifetime: accessTokenLifetime,
      refresh_token_lifetime: refreshTokenLifetime,
      // T.3: opt-in DPoP binding. The server stores this as a
      // boolean flag on the client.
      dpop_bound: dpopBound,
    }
    if (grantTypes.includes('authorization_code')) {
      payload.redirect_uris = redirectUris.map(u => u.trim()).filter(Boolean)
      payload.allowed_post_logout_redirect_uris = allowedPostLogoutRedirectUris.map(u => u.trim()).filter(Boolean)
    }
    // T.2: attach the public_jwk only when the selected method
    // requires it. The textarea is JSON-encoded; validation
    // happens client-side before the payload is sent.
    if (authMethod === 'private_key_jwt' && publicJwkText.trim()) {
      try {
        payload.public_jwk = JSON.parse(publicJwkText)
      } catch {
        throw new Error('public_jwk is not valid JSON')
      }
    }
    return payload
  }

  const handleCreate = async () => {
    if (!validateForm()) return
    setSaving(true); setFormError(null)
    try {
      const res = await api.post<{
        client_id: string
        client_secret: string
        // T.2: server returns the symmetric key in plaintext at
        // creation time. May be ``null`` for non-JWT methods.
        client_secret_jwt_key?: string | null
      }>('/api/oauth-clients', buildPayload())
      setCreatedClientData({
        client_id: res.client_id,
        client_secret: res.client_secret,
        client_secret_jwt_key: res.client_secret_jwt_key ?? null,
      })
      // Keep the wizard modal OPEN on the success screen; the "Done"
      // button closes everything.
      setShowSuccess(true)
      notify.success('Client created.')
      await onSaved()
    } catch (err: unknown) {
      setFormError(friendlyError(err instanceof Error ? err.message : 'Failed to create client'))
    } finally { setSaving(false) }
  }

  const handleUpdate = async () => {
    if (!editClientId || !validateForm()) return
    setSaving(true); setFormError(null)
    try {
      await api.put(`/api/oauth-clients/${editClientId}`, buildPayload())
      notify.success('Client updated.')
      await onSaved()
      onClose()
    } catch (err: unknown) {
      setFormError(friendlyError(err instanceof Error ? err.message : 'Failed to update client'))
    } finally { setSaving(false) }
  }

  const handleSubmit = async () => {
    if (editClientId) await handleUpdate()
    else await handleCreate()
  }

  const toggleGrantType = (g: GrantType) => {
    setGrantTypes(prev => prev.includes(g) ? prev.filter(x => x !== g) : [...prev, g])
    setFormErrors({ ...formErrors, grant_types: '' })
    if (g === 'authorization_code' && !redirectUris.length) setRedirectUris([''])
  }

  const addRedirectUri = () => setRedirectUris([...redirectUris, ''])
  const removeRedirectUri = (i: number) => setRedirectUris(redirectUris.filter((_, idx) => idx !== i))
  const updateRedirectUri = (i: number, v: string) => {
    const next = [...redirectUris]; next[i] = v
    setRedirectUris(next); setFormErrors({...formErrors, redirect_uris: ''})
  }

  const addLogoutUri = () => setAllowedPostLogoutRedirectUris([...allowedPostLogoutRedirectUris, ''])
  const removeLogoutUri = (i: number) => setAllowedPostLogoutRedirectUris(allowedPostLogoutRedirectUris.filter((_, idx) => idx !== i))
  const updateLogoutUri = (i: number, v: string) => {
    const next = [...allowedPostLogoutRedirectUris]; next[i] = v
    setAllowedPostLogoutRedirectUris(next)
  }

  const showRedirectUris = grantTypes.includes('authorization_code')
  const showLogoutUris = grantTypes.includes('authorization_code')
  const showBreakingChangeWarning = editClientId && (
    JSON.stringify([...grantTypes].sort()) !== JSON.stringify([...originalGrantTypes].sort()) ||
    isConfidential !== originalIsConfidential
  )

  return {
    editClientId,
    name, setName,
    description, setDescription,
    grantTypes, toggleGrantType,
    isConfidential, setIsConfidential,
    authMethod, setAuthMethod,
    redirectUris, updateRedirectUri, removeRedirectUri, addRedirectUri,
    allowedPostLogoutRedirectUris, updateLogoutUri, removeLogoutUri, addLogoutUri,
    requirePkce, setRequirePkce,
    requireConsent, setRequireConsent,
    homepageUri, setHomepageUri,
    logoUri, setLogoUri,
    termsUri, setTermsUri,
    privacyUri, setPrivacyUri,
    allowedScopes, setAllowedScopes,
    accessTokenLifetime, setAccessTokenLifetime,
    refreshTokenLifetime, setRefreshTokenLifetime,
    branding, setBranding,
    brandingMode, setBrandingMode,
    modeBrand, setModeBrand,
    showAdvanced, setShowAdvanced,
    saving,
    formError, setFormError,
    formErrors, setFormErrors,
    publicJwkText, setPublicJwkText,
    publicJwkError, setPublicJwkError,
    dpopBound, setDpopBound,
    wizardStep, setWizardStep,
    showSuccess, setShowSuccess,
    createdClientData,
    selectedTemplate,
    applyTemplate,
    checkFormValid,
    nextStep, prevStep, canGoNext,
    handleSubmit,
    showRedirectUris,
    showLogoutUris,
    showBreakingChangeWarning,
  }
}
