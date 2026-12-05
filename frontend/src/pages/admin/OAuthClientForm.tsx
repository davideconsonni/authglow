// Create/edit modal for an OAuth client. Owns the wizard, form state,
// validation and the create-success screen; the page only decides when
// to open it and refreshes the list through `onSaved`.

import { useState } from 'react'
import {
  AlertTriangle, ArrowLeft, ArrowRight, CheckCircle2, ChevronDown,
  ChevronRight, ExternalLink, Loader2, Save, Trash2, X,
} from 'lucide-react'
import { api } from '../../lib/api'
import { cn } from '../../lib/utils'
import { Banner } from '../../components/shared/Banner'
import { FieldError } from '../../components/shared/FieldError'
import { CopyButton } from '../../components/shared/CopyButton'
import { ScopePicker } from '../../components/shared/ScopePicker'
import { notify } from '../../stores/toastStore'
import { ClientSnippetsList } from './ClientSnippetsList'
import {
  ALL_GRANT_TYPES,
  TEMPLATES,
  friendlyError,
  type AuthMethod,
  type GrantType,
  type OAuthClient,
  type Template,
} from './oauthClientConfig'

function ColorField(props: {
  label: string
  value: string
  swatchFallback: string
  placeholder?: string
  onChange: (v: string) => void
}) {
  const { label, value, swatchFallback, placeholder, onChange } = props
  return (
    <div>
      <label className="mb-1.5 block text-[11px] font-medium text-text-muted">{label}</label>
      <div className="flex gap-2">
        <input
          type="color"
          value={value || swatchFallback}
          onChange={(e) => onChange(e.target.value)}
          className="h-8 w-8 rounded border border-surface-2 bg-surface-1 cursor-pointer"
          aria-label={`${label} color picker`}
        />
        <input
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className="flex-1 rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs font-mono text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
        />
      </div>
    </div>
  )
}

function TextInput(props: {
  value: string
  onChange: (v: string) => void
  placeholder?: string
  'data-testid'?: string
  type?: string
  autoFocus?: boolean
}) {
  return (
    <input
      type={props.type || 'text'}
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
      placeholder={props.placeholder}
      data-testid={props['data-testid']}
      autoFocus={props.autoFocus}
      className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20"
    />
  )
}

export interface OAuthClientFormProps {
  /** `null` opens the create wizard; a client opens edit mode. */
  client: OAuthClient | null
  onClose: () => void
  onSaved: () => unknown
}

export function OAuthClientForm({ client, onClose, onSaved }: OAuthClientFormProps) {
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

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-8" onClick={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative z-10 flex w-full max-w-3xl flex-col rounded-2xl border border-surface-2 bg-surface-1 shadow-glow-accent max-h-[calc(100vh-4rem)]">
        {/* Header - matches TokenClaimsTab style */}
        <div className="flex flex-shrink-0 items-center justify-between border-b border-surface-2 px-6 py-4">
          <div>
            <h3 className="text-lg font-semibold text-text-primary">
              {editClientId ? 'Edit OAuth Client' : 'New OAuth Client'}
            </h3>
            {editClientId && (
              <p className="mt-0.5 text-xs text-text-muted">
                <code className="text-text-secondary">{editClientId}</code>
              </p>
            )}
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-text-muted hover:bg-surface-2 hover:text-text-secondary"
            aria-label="Close"
          >
            <X size={16} />
          </button>
        </div>
        {/* Stepper */}
        {!editClientId && !showSuccess && (
          <div className="flex-shrink-0 border-b border-surface-2 px-6 py-4" role="navigation" aria-label="Wizard steps">
            <div className="flex items-center gap-2">
              {[
                { num: 1, label: 'Template' },
                { num: 2, label: 'Identity' },
                { num: 3, label: 'Security' },
                { num: 4, label: 'Tokens & Branding' },
              ].map((step, idx) => (
                <div key={step.num} className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => step.num <= wizardStep && setWizardStep(step.num)}
                    disabled={step.num > wizardStep}
                    className={cn(
                      'flex items-center gap-1.5 text-[11px] font-medium transition-colors',
                      step.num === wizardStep
                        ? 'text-brand-accent'
                        : step.num < wizardStep
                        ? 'text-semantic-success'
                        : 'text-text-muted cursor-not-allowed'
                    )}
                    aria-current={step.num === wizardStep ? 'step' : undefined}
                  >
                    <span className={cn(
                      'flex h-6 w-6 items-center justify-center rounded-full text-[10px] font-semibold',
                      step.num === wizardStep
                        ? 'bg-brand-wash text-brand-accent border border-brand-accent'
                        : step.num < wizardStep
                        ? 'bg-semantic-success/10 text-semantic-success border border-semantic-success'
                        : 'bg-surface-2 text-text-muted border border-surface-3'
                    )}>
                      {step.num < wizardStep ? <CheckCircle2 size={10} /> : step.num}
                    </span>
                    <span className="hidden sm:inline">{step.label}</span>
                  </button>
                  {idx < 3 && (
                    <div className={cn(
                      'flex-1 h-0.5 rounded',
                      idx + 1 < wizardStep ? 'bg-semantic-success' : 'bg-surface-2'
                    )} />
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
        <div className="flex-1 overflow-y-auto p-6">
          {formError && (
            <div className="mb-4">
              <Banner
                variant="error"
                sticky
                onDismiss={() => setFormError(null)}
                data-testid="oauth-client-form-error"
              >
                {formError}
              </Banner>
            </div>
          )}
          {!editClientId && !showSuccess && wizardStep === 1 && (
            <div className="mb-6">
              <p className="mb-3 text-sm text-text-muted">Choose a template to pre-fill recommended settings</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {TEMPLATES.map(t => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => { applyTemplate(t); setWizardStep(2); }}
                    data-testid={`template-${t.id}`}
                    className={cn(
                      'flex flex-col items-start gap-2 rounded-xl border p-4 transition-all text-left',
                      selectedTemplate === t.id
                        ? 'border-brand-accent bg-brand-wash shadow-glow-accent/20'
                        : 'border-surface-2 hover:border-surface-3 hover:bg-surface-2'
                    )}
                  >
                    <div className="flex items-center gap-2">
                      <div className={cn(
                        'flex h-8 w-8 items-center justify-center rounded-lg',
                        selectedTemplate === t.id ? 'bg-brand-accent text-white' : 'bg-surface-2 text-text-secondary'
                      )}>
                        <t.icon size={16} />
                      </div>
                      <div>
                        <p className="font-medium text-sm text-text-primary">{t.label}</p>
                        <p className="text-[11px] text-text-muted">{t.desc}</p>
                      </div>
                    </div>
                    {selectedTemplate === t.id && (
                      <div className="flex w-full items-center justify-end">
                        <CheckCircle2 size={16} className="text-brand-accent" />
                      </div>
                    )}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Breaking change warning in edit mode */}
          {showBreakingChangeWarning && (
            <div className="flex items-start gap-2 rounded-xl border border-semantic-warning/30 bg-semantic-warning/10 px-4 py-3 text-xs text-semantic-warning mb-5" data-testid="breaking-change-warning">
              <AlertTriangle size={16} className="mt-0.5 shrink-0" />
              <div>
                <p className="font-semibold">Heads up: changing grant types or client type can break existing integrations.</p>
                <p className="mt-1 text-text-muted">Apps currently using this client may stop working. Consider rotating the secret or notifying clients first.</p>
              </div>
            </div>
          )}

          {/* Wizard Step 2: Identity */}
          {!editClientId && !showSuccess && wizardStep === 2 && (
            <div className="space-y-4">
              <div>
                <label className="mb-1 block text-[11px] font-medium text-text-secondary">Application name <span className="text-semantic-error">*</span></label>
                <TextInput value={name} onChange={v => { setName(v); setFormErrors({...formErrors, name: ''}) }} placeholder="My Application" data-testid="client-name-input" autoFocus />
                {formErrors.name && <FieldError id="client-name-error">{formErrors.name}</FieldError>}
              </div>

              <div>
                <label className="mb-1 block text-[11px] font-medium text-text-secondary">Description</label>
                <textarea value={description} onChange={e => setDescription(e.target.value)} placeholder="What does this client do?" rows={2} className="w-full rounded-xl border border-surface-2 bg-surface-1 px-3 py-2 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20 resize-y" />
              </div>
            </div>
          )}

          {/* Wizard Step 3: Security */}
          {!editClientId && !showSuccess && wizardStep === 3 && (
            <div className="space-y-4">
              <SecuritySection
                grantTypes={grantTypes}
                toggleGrantType={toggleGrantType}
                formErrors={formErrors}
                isConfidential={isConfidential}
                setIsConfidential={setIsConfidential}
                authMethod={authMethod}
                setAuthMethod={setAuthMethod}
                setRequirePkce={setRequirePkce}
                editClientId={editClientId}
                publicJwkText={publicJwkText}
                setPublicJwkText={setPublicJwkText}
                publicJwkError={publicJwkError}
                setPublicJwkError={setPublicJwkError}
                setFormErrors={setFormErrors}
                showRedirectUris={showRedirectUris}
                showLogoutUris={showLogoutUris}
                redirectUris={redirectUris}
                updateRedirectUri={updateRedirectUri}
                removeRedirectUri={removeRedirectUri}
                addRedirectUri={addRedirectUri}
                allowedPostLogoutRedirectUris={allowedPostLogoutRedirectUris}
                updateLogoutUri={updateLogoutUri}
                removeLogoutUri={removeLogoutUri}
                addLogoutUri={addLogoutUri}
                requirePkce={requirePkce}
                requireConsent={requireConsent}
                setRequireConsent={setRequireConsent}
                dpopBound={dpopBound}
                setDpopBound={setDpopBound}
              />
            </div>
          )}

          {/* Wizard Step 4: Tokens & Branding (Advanced) */}
          {!editClientId && !showSuccess && wizardStep === 4 && (
            <div className="space-y-4">
              <AdvancedSection
                allowedScopes={allowedScopes}
                setAllowedScopes={setAllowedScopes}
                homepageUri={homepageUri}
                setHomepageUri={setHomepageUri}
                logoUri={logoUri}
                setLogoUri={setLogoUri}
                termsUri={termsUri}
                setTermsUri={setTermsUri}
                privacyUri={privacyUri}
                setPrivacyUri={setPrivacyUri}
                brandingMode={brandingMode}
                setBrandingMode={setBrandingMode}
                modeBrand={modeBrand}
                setModeBrand={setModeBrand}
                branding={branding}
                setBranding={setBranding}
                accessTokenLifetime={accessTokenLifetime}
                setAccessTokenLifetime={setAccessTokenLifetime}
                refreshTokenLifetime={refreshTokenLifetime}
                setRefreshTokenLifetime={setRefreshTokenLifetime}
              />
            </div>
          )}

          {/* Edit mode: show all fields (original behavior) */}
          {editClientId && (
            <div className="grid grid-cols-2 gap-5 mb-5">
              {/* Left column: Application identity */}
              <div className="space-y-3">
                <p className="text-xs font-medium text-text-muted uppercase tracking-wider">Identity</p>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-text-secondary">Application name <span className="text-semantic-error">*</span></label>
                  <TextInput value={name} onChange={v => { setName(v); setFormErrors({...formErrors, name: ''}) }} placeholder="My Application" data-testid="client-name-input" autoFocus />
                  {formErrors.name && <FieldError id="client-name-error">{formErrors.name}</FieldError>}
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-text-secondary">Description</label>
                  <textarea value={description} onChange={e => setDescription(e.target.value)} placeholder="What does this client do?" rows={2} className="w-full rounded-xl border border-surface-2 bg-surface-1 px-3 py-2 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20 resize-y" />
                </div>

                <div>
                  <label className="mb-1.5 block text-[11px] font-medium text-text-secondary">Grant types <span className="text-semantic-error">*</span></label>
                  <div className="space-y-1">
                    {ALL_GRANT_TYPES.map(g => (
                      <label key={g.id} className={cn(
                        'flex items-center gap-2 rounded-lg px-2.5 py-1.5 cursor-pointer transition-colors',
                        grantTypes.includes(g.id) ? 'bg-brand-wash' : 'hover:bg-surface-2'
                      )}>
                        <input
                          type="checkbox"
                          checked={grantTypes.includes(g.id)}
                          onChange={() => toggleGrantType(g.id)}
                          data-testid={`grant-${g.id}`}
                          className="h-3.5 w-3.5 rounded border-surface-3 text-brand-accent focus:ring-brand-accent/20"
                        />
                        <span className="text-xs text-text-primary">{g.label}</span>
                      </label>
                    ))}
                  </div>
                  {formErrors.grant_types && <FieldError id="client-grants-error">{formErrors.grant_types}</FieldError>}
                </div>
              </div>

              {/* Right column: Security configuration */}
              <div className="space-y-4">
                <p className="text-xs font-medium text-text-muted uppercase tracking-wider">Security</p>
                <SecuritySection
                  grantTypes={grantTypes}
                  toggleGrantType={toggleGrantType}
                  formErrors={formErrors}
                  isConfidential={isConfidential}
                  setIsConfidential={setIsConfidential}
                  authMethod={authMethod}
                  setAuthMethod={setAuthMethod}
                  setRequirePkce={setRequirePkce}
                  editClientId={editClientId}
                  publicJwkText={publicJwkText}
                  setPublicJwkText={setPublicJwkText}
                  publicJwkError={publicJwkError}
                  setPublicJwkError={setPublicJwkError}
                  setFormErrors={setFormErrors}
                  showRedirectUris={showRedirectUris}
                  showLogoutUris={showLogoutUris}
                  redirectUris={redirectUris}
                  updateRedirectUri={updateRedirectUri}
                  removeRedirectUri={removeRedirectUri}
                  addRedirectUri={addRedirectUri}
                  allowedPostLogoutRedirectUris={allowedPostLogoutRedirectUris}
                  updateLogoutUri={updateLogoutUri}
                  removeLogoutUri={removeLogoutUri}
                  addLogoutUri={addLogoutUri}
                  requirePkce={requirePkce}
                  requireConsent={requireConsent}
                  setRequireConsent={setRequireConsent}
                  dpopBound={dpopBound}
                  setDpopBound={setDpopBound}
                  hideGrantTypes
                />
              </div>
            </div>
          )}

          {/* Advanced (collapsible) */}
          <button type="button" onClick={() => setShowAdvanced(!showAdvanced)} className="flex w-full items-center gap-1.5 text-xs font-medium text-text-muted hover:text-text-secondary transition-colors mb-5">
            {showAdvanced ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            Advanced: branding, scopes, token lifetimes
          </button>

          {showAdvanced && (
            <div className="space-y-4 rounded-xl border border-surface-2 bg-nested-panel p-4 mb-5">
              <AdvancedSection
                allowedScopes={allowedScopes}
                setAllowedScopes={setAllowedScopes}
                homepageUri={homepageUri}
                setHomepageUri={setHomepageUri}
                logoUri={logoUri}
                setLogoUri={setLogoUri}
                termsUri={termsUri}
                setTermsUri={setTermsUri}
                privacyUri={privacyUri}
                setPrivacyUri={setPrivacyUri}
                brandingMode={brandingMode}
                setBrandingMode={setBrandingMode}
                modeBrand={modeBrand}
                setModeBrand={setModeBrand}
                branding={branding}
                setBranding={setBranding}
                accessTokenLifetime={accessTokenLifetime}
                setAccessTokenLifetime={setAccessTokenLifetime}
                refreshTokenLifetime={refreshTokenLifetime}
                setRefreshTokenLifetime={setRefreshTokenLifetime}
              />
            </div>
          )}

          {/* Wizard Footer */}
          {!editClientId && !showSuccess && (
            <div className="flex flex-shrink-0 gap-3 border-t border-surface-2 p-4">
              <button
                type="button"
                onClick={prevStep}
                disabled={wizardStep === 1}
                className="flex-1 rounded-xl border border-surface-2 px-4 py-2.5 text-sm text-text-secondary hover:bg-surface-2 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <ArrowLeft size={14} className="inline mr-1" /> Back
              </button>
              <button
                type="button"
                onClick={nextStep}
                disabled={!canGoNext() || wizardStep === 4}
                className="flex-1 rounded-xl border border-surface-2 px-4 py-2.5 text-sm text-text-secondary hover:bg-surface-2 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Next <ArrowRight size={14} className="inline ml-1" />
              </button>
              <button
                type="button"
                onClick={handleSubmit}
                disabled={wizardStep !== 4 || saving || !checkFormValid()}
                data-testid="create-client-submit"
                className="btn-cta flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-cta px-4 py-2.5 text-sm font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02] disabled:hover:scale-100 disabled:opacity-50"
              >
                {saving ? <Loader2 size={16} className="animate-spin" /> : <Save size={16} />}
                Create
              </button>
            </div>
          )}

          {/* Edit mode footer */}
          {editClientId && (
            <div className="border-t border-surface-2 p-4">
              <ClientSnippetsList
                clientId={editClientId}
                clientSecret="<YOUR_CLIENT_SECRET>"
                secretKnown={false}
                startCollapsed
              />
            </div>
          )}
          {editClientId && (
            <div className="flex flex-shrink-0 gap-3 border-t border-surface-2 p-4">
              <button type="button" onClick={onClose} className="flex-1 rounded-xl border border-surface-2 px-4 py-2.5 text-sm text-text-secondary hover:bg-surface-2 transition-colors">Cancel</button>
              <button type="button" onClick={handleSubmit} disabled={saving} data-testid="update-client-submit" className="btn-cta flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-cta px-4 py-2.5 text-sm font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02] disabled:hover:scale-100">
                {saving ? <Loader2 size={16} className="animate-spin" /> : <Save size={16} />}
                Update
              </button>
            </div>
          )}

          {/* Success Screen */}
          {showSuccess && createdClientData && (
            <div className="flex-1 overflow-y-auto p-6">
              <div className="text-center py-8">
                <div className="mx-auto mb-4 flex h-16 w-16 items-center justify-center rounded-full bg-semantic-success/10">
                  <CheckCircle2 size={32} className="text-semantic-success" />
                </div>
                <h3 className="text-lg font-semibold text-text-primary">Client Created Successfully</h3>
                <p className="mt-2 text-sm text-text-muted">Your OAuth client is ready. Copy the credentials below — they won't be shown again.</p>
              </div>

              <div className="space-y-4 mb-6">
                <div className="rounded-xl border border-surface-2 bg-surface-1 p-4">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-xs font-medium text-text-muted uppercase">Client ID</span>
                    <CopyButton text={createdClientData.client_id} label="Copy" className="flex-shrink-0" />
                  </div>
                  <code className="block w-full break-words rounded-lg bg-surface-2 px-3 py-2 text-sm font-mono text-text-primary">{createdClientData.client_id}</code>
                </div>

                <div className="rounded-xl border border-surface-2 bg-surface-1 p-4">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-xs font-medium text-text-muted uppercase">Client Secret</span>
                    <CopyButton text={createdClientData.client_secret} label="Copy" className="flex-shrink-0" />
                  </div>
                  <code className="block w-full break-words rounded-lg bg-surface-2 px-3 py-2 text-sm font-mono text-text-primary">{createdClientData.client_secret}</code>
                  <p className="mt-1 text-xs text-semantic-warning">Store this securely. It cannot be recovered.</p>
                </div>

                {createdClientData.client_secret_jwt_key && (
                  <div className="rounded-xl border border-surface-2 bg-surface-1 p-4">
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-xs font-medium text-text-muted uppercase">JWT Signing Key (HS256)</span>
                      <CopyButton text={createdClientData.client_secret_jwt_key} label="Copy" className="flex-shrink-0" />
                    </div>
                    <code className="block w-full break-words rounded-lg bg-surface-2 px-3 py-2 text-sm font-mono text-text-primary">{createdClientData.client_secret_jwt_key}</code>
                    <p className="mt-1 text-xs text-semantic-warning">Used for client_secret_jwt auth. Store securely.</p>
                  </div>
                )}
              </div>

              {/* Code Snippets */}
              <div className="border-t border-surface-2 pt-6">
                <ClientSnippetsList
                  clientId={createdClientData.client_id}
                  clientSecret={createdClientData.client_secret}
                  secretKnown
                />
              </div>

              <div className="mt-6 flex gap-3">
                <button onClick={() => { setShowSuccess(false); onClose() }} className="btn-cta flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-cta px-4 py-2.5 text-sm font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02]">
                  Done
                </button>
                <a href={`/admin/playground?client_id=${createdClientData.client_id}`} target="_blank" rel="noopener noreferrer" className="btn-cta flex-1 items-center justify-center gap-2 rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm font-semibold text-text-primary shadow-glow-accent transition-all hover:scale-[1.02]">
                  <ExternalLink size={14} /> Test in Playground
                </a>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Reused sections
// ---------------------------------------------------------------------------

interface SecuritySectionProps {
  grantTypes: GrantType[]
  toggleGrantType: (g: GrantType) => void
  formErrors: Record<string, string>
  isConfidential: boolean
  setIsConfidential: (v: boolean) => void
  authMethod: AuthMethod
  setAuthMethod: (v: AuthMethod) => void
  setRequirePkce: (v: boolean) => void
  editClientId: string | null
  publicJwkText: string
  setPublicJwkText: (v: string) => void
  publicJwkError: string | null
  setPublicJwkError: (v: string | null) => void
  setFormErrors: (v: Record<string, string>) => void
  showRedirectUris: boolean
  showLogoutUris: boolean
  redirectUris: string[]
  updateRedirectUri: (i: number, v: string) => void
  removeRedirectUri: (i: number) => void
  addRedirectUri: () => void
  allowedPostLogoutRedirectUris: string[]
  updateLogoutUri: (i: number, v: string) => void
  removeLogoutUri: (i: number) => void
  addLogoutUri: () => void
  requirePkce: boolean
  requireConsent: boolean
  setRequireConsent: (v: boolean) => void
  dpopBound: boolean
  setDpopBound: (v: boolean) => void
  /** Edit mode already renders grant types in the left column. */
  hideGrantTypes?: boolean
}

function SecuritySection(props: SecuritySectionProps) {
  const {
    grantTypes, toggleGrantType, formErrors, isConfidential, setIsConfidential,
    authMethod, setAuthMethod, setRequirePkce, editClientId, publicJwkText,
    setPublicJwkText, publicJwkError, setPublicJwkError, setFormErrors,
    showRedirectUris, showLogoutUris, redirectUris, updateRedirectUri,
    removeRedirectUri, addRedirectUri, allowedPostLogoutRedirectUris,
    updateLogoutUri, removeLogoutUri, addLogoutUri, requirePkce, requireConsent,
    setRequireConsent, dpopBound, setDpopBound, hideGrantTypes = false,
  } = props

  return (
    <div className="rounded-xl border border-surface-2 bg-nested-panel p-4 space-y-4">
      {!hideGrantTypes && (
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-secondary">Grant types <span className="text-semantic-error">*</span></label>
          <div className="space-y-1">
            {ALL_GRANT_TYPES.map(g => (
              <label key={g.id} className={cn(
                'flex items-center gap-2 rounded-lg px-2.5 py-1.5 cursor-pointer transition-colors',
                grantTypes.includes(g.id) ? 'bg-brand-wash' : 'hover:bg-surface-2'
              )}>
                <input
                  type="checkbox"
                  checked={grantTypes.includes(g.id)}
                  onChange={() => toggleGrantType(g.id)}
                  data-testid={`grant-${g.id}`}
                  className="h-3.5 w-3.5 rounded border-surface-3 text-brand-accent focus:ring-brand-accent/20"
                />
                <span className="text-xs text-text-primary">{g.label}</span>
              </label>
            ))}
          </div>
          {formErrors.grant_types && <FieldError id="client-grants-error">{formErrors.grant_types}</FieldError>}
        </div>
      )}

      <div>
        <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Client type</label>
        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={() => { setIsConfidential(true); setAuthMethod('client_secret_basic') }}
            data-testid="client-type-confidential"
            className={cn(
              'flex-1 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition-colors',
              isConfidential ? 'border-brand-accent bg-brand-wash text-brand-accent' : 'border-surface-2 text-text-muted hover:bg-surface-1'
            )}
          >
            Confidential
          </button>
          <button
            type="button"
            onClick={() => { setIsConfidential(false); setAuthMethod('none'); setRequirePkce(true) }}
            data-testid="client-type-public"
            className={cn(
              'flex-1 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition-colors',
              !isConfidential ? 'border-brand-accent bg-brand-wash text-brand-accent' : 'border-surface-2 text-text-muted hover:bg-surface-1'
            )}
          >
            Public
          </button>
        </div>
        <p className="mt-1 text-[10px] text-text-muted">
          {isConfidential ? 'Has a client secret. Server-side apps.' : 'No secret. SPAs / mobile. PKCE required.'}
        </p>
      </div>

      <div>
        <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Auth method</label>
        <select
          value={authMethod}
          onChange={e => setAuthMethod(e.target.value as AuthMethod)}
          disabled={!isConfidential}
          className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-[11px] text-text-primary focus:border-brand-accent focus:outline-none btn-cta disabled:cursor-not-allowed"
        >
          <option value="client_secret_basic">client_secret_basic</option>
          <option value="client_secret_post">client_secret_post</option>
          {/* T.2: FAPI 2.0 / RFC 7521 alternatives. */}
          <option value="client_secret_jwt">client_secret_jwt (HS256)</option>
          <option value="private_key_jwt">private_key_jwt (RS256)</option>
          {!isConfidential && <option value="none">none (public)</option>}
        </select>
        <p className="mt-1 text-[10px] text-text-muted">
          {authMethod === 'client_secret_jwt' && 'Symmetric key is generated server-side and shown once.'}
          {authMethod === 'private_key_jwt' && 'Upload the public JWK below. Sign client_assertions with the matching private key.'}
          {(authMethod === 'client_secret_basic' || authMethod === 'client_secret_post') && 'Shared secret — the operator stores it.'}
        </p>
      </div>

      {/* T.2: client_secret_jwt key indicator (read-only). */}
      {authMethod === 'client_secret_jwt' && (
        <div className="rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-[10px] text-text-muted">
          {editClientId
            ? 'A symmetric key is configured. Use Rotate JWT key to issue a new one (the old key is invalidated immediately).'
            : 'A symmetric key will be generated and shown once after creation.'}
        </div>
      )}

      {/* T.2: public JWK input for private_key_jwt. */}
      {authMethod === 'private_key_jwt' && (
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">
            Public JWK (JSON)
          </label>
          <textarea
            value={publicJwkText}
            onChange={e => { setPublicJwkText(e.target.value); setPublicJwkError(null); setFormErrors({ ...formErrors, public_jwk: '' }) }}
            placeholder={'{\n  "kty": "RSA",\n  "n": "...",\n  "e": "AQAB"\n}'}
            rows={5}
            data-testid="public-jwk-input"
            className="w-full rounded-lg border border-surface-2 bg-surface-1 px-2.5 py-1.5 text-[11px] font-mono text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
          {publicJwkError && <FieldError id="public-jwk-error">{publicJwkError}</FieldError>}
          {!publicJwkError && formErrors.public_jwk && <FieldError id="public-jwk-error">{formErrors.public_jwk}</FieldError>}
        </div>
      )}

      {showRedirectUris && (
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Redirect URIs <span className="text-semantic-error">*</span></label>
          <div className="space-y-1.5">
            {redirectUris.map((uri, i) => (
              <div key={i} className="flex items-center gap-1.5">
                <input value={uri} onChange={e => updateRedirectUri(i, e.target.value)} placeholder={`https://app.example.com/cb${i+1}`} data-testid={`client-uri-input-${i}`} type="url" spellCheck={false} autoComplete="off" className="flex-1 rounded-lg border border-surface-2 bg-surface-1 px-2.5 py-1.5 text-[11px] font-mono text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
                {redirectUris.length > 1 && <button type="button" onClick={() => removeRedirectUri(i)} className="shrink-0 text-text-muted hover:text-semantic-error"><Trash2 size={12} /></button>}
              </div>
            ))}
          </div>
          <button type="button" onClick={addRedirectUri} className="mt-1.5 text-[11px] text-brand-accent hover:text-brand-cool font-medium">+ Add URI</button>
          {formErrors.redirect_uris && <FieldError id="client-redirect-uris-error">{formErrors.redirect_uris}</FieldError>}
        </div>
      )}

      {showLogoutUris && (
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Logout Redirect URIs <span className="text-text-muted">(optional)</span></label>
          <p className="mb-1.5 text-[10px] text-text-muted">Where to redirect users after logout (OIDC post_logout_redirect_uri)</p>
          <div className="space-y-1.5">
            {allowedPostLogoutRedirectUris.map((uri, i) => (
              <div key={i} className="flex items-center gap-1.5">
                <input value={uri} onChange={e => updateLogoutUri(i, e.target.value)} placeholder={`https://app.example.com/logout${i+1}`} data-testid={`client-logout-uri-input-${i}`} autoComplete="off" className="flex-1 rounded-lg border border-surface-2 bg-surface-1 px-2.5 py-1.5 text-[11px] font-mono text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
                {allowedPostLogoutRedirectUris.length > 1 && <button type="button" onClick={() => removeLogoutUri(i)} className="shrink-0 text-text-muted hover:text-semantic-error"><Trash2 size={12} /></button>}
              </div>
            ))}
          </div>
          <button type="button" onClick={addLogoutUri} className="mt-1.5 text-[11px] text-brand-accent hover:text-brand-cool font-medium">+ Add URI</button>
        </div>
      )}

      <div className="space-y-2 pt-1 border-t border-surface-2">
        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={isConfidential ? requirePkce : true}
            onChange={e => setRequirePkce(e.target.checked)}
            disabled={!isConfidential}
            className="h-3.5 w-3.5 rounded border-surface-3 text-brand-accent focus:ring-brand-accent/20 btn-cta"
          />
          <span className={cn('text-[11px]', !isConfidential && 'text-text-muted')}>
            Require PKCE
            {!isConfidential && <span className="ml-1 text-[10px]">(required)</span>}
          </span>
        </label>
        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={requireConsent}
            onChange={e => setRequireConsent(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-surface-3 text-brand-accent focus:ring-brand-accent/20"
          />
          <span className="text-[11px] text-text-primary">Require consent screen</span>
        </label>

        {/* T.3: DPoP binding toggle (RFC 9449). */}
        <label className="flex items-center gap-2 cursor-pointer" data-testid="dpop-bound-label">
          <input
            type="checkbox"
            checked={dpopBound}
            onChange={e => setDpopBound(e.target.checked)}
            data-testid="dpop-bound-toggle"
            className="h-3.5 w-3.5 rounded border-surface-3 text-brand-accent focus:ring-brand-accent/20"
          />
          <span className="text-[11px] text-text-primary">
            DPoP-bound tokens
            <span className="ml-1 text-[10px] text-text-muted">(FAPI 2.0)</span>
          </span>
        </label>
        {dpopBound && (
          <p className="text-[10px] text-text-muted pl-5">
            Client must generate an ES256 key pair and sign a DPoP proof JWT on every request.
          </p>
        )}
      </div>
    </div>
  )
}

interface AdvancedSectionProps {
  allowedScopes: string
  setAllowedScopes: (v: string) => void
  homepageUri: string
  setHomepageUri: (v: string) => void
  logoUri: string
  setLogoUri: (v: string) => void
  termsUri: string
  setTermsUri: (v: string) => void
  privacyUri: string
  setPrivacyUri: (v: string) => void
  brandingMode: 'base' | 'light' | 'dark'
  setBrandingMode: (v: 'base' | 'light' | 'dark') => void
  modeBrand: Record<string, string>
  setModeBrand: (patch: Record<string, string>) => void
  branding: Record<string, string>
  setBranding: (v: Record<string, string>) => void
  accessTokenLifetime: number
  setAccessTokenLifetime: (v: number) => void
  refreshTokenLifetime: number
  setRefreshTokenLifetime: (v: number) => void
}

function AdvancedSection(props: AdvancedSectionProps) {
  const {
    allowedScopes, setAllowedScopes, homepageUri, setHomepageUri, logoUri,
    setLogoUri, termsUri, setTermsUri, privacyUri, setPrivacyUri,
    brandingMode, setBrandingMode, modeBrand, setModeBrand, branding,
    setBranding, accessTokenLifetime, setAccessTokenLifetime,
    refreshTokenLifetime, setRefreshTokenLifetime,
  } = props

  return (
    <>
      <div>
        <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Allowed scopes</label>
        <ScopePicker value={allowedScopes} onChange={setAllowedScopes} placeholder="Add custom scope" />
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Homepage URI</label>
          <input value={homepageUri} onChange={e => setHomepageUri(e.target.value)} placeholder="https://app.example.com" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
        </div>
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Logo URI</label>
          <input value={logoUri} onChange={e => setLogoUri(e.target.value)} placeholder="https://app.example.com/logo.png" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
        </div>
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Terms URI</label>
          <input value={termsUri} onChange={e => setTermsUri(e.target.value)} placeholder="https://app.example.com/tos" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
        </div>
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Privacy URI</label>
          <input value={privacyUri} onChange={e => setPrivacyUri(e.target.value)} placeholder="https://app.example.com/privacy" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
        </div>
      </div>

      <div className="pt-3 border-t border-surface-2">
        <div className="mb-1 flex items-center justify-between">
          <h4 className="text-[11px] font-semibold text-text-muted uppercase tracking-wider">Consent Page Branding</h4>
          <div className="flex items-center gap-1" role="tablist" aria-label="Branding variant">
            {([['base', 'Shared'], ['light', 'Light'], ['dark', 'Dark']] as const).map(([m, l]) => (
              <button
                key={m}
                type="button"
                role="tab"
                aria-selected={brandingMode === m}
                data-testid={`branding-mode-${m}`}
                onClick={() => setBrandingMode(m)}
                className={cn(
                  'rounded-lg px-2.5 py-1 text-[11px] font-medium transition-colors',
                  brandingMode === m ? 'bg-brand-wash text-brand-accent' : 'text-text-muted hover:bg-surface-2',
                )}
              >
                {l}
              </button>
            ))}
          </div>
        </div>
        <p className="mb-3 text-[10px] text-text-muted">
          {brandingMode === 'base'
            ? 'Defaults for both themes: use these when the client has a single palette. The variants below only override the fields you fill in.'
            : brandingMode === 'light'
              ? 'Only set these if the light theme should differ from the Shared values. Leave empty to inherit.'
              : 'Only set these if the dark theme should differ from the Shared values. A light Shared surface inherited here is automatically darkened.'}
        </p>
        <div className="grid grid-cols-2 gap-3">
          <ColorField
            label="Primary color"
            value={modeBrand.primary_color || ''}
            swatchFallback={brandingMode === 'base' ? '#6366f1' : (branding.primary_color || '#6366f1')}
            placeholder={brandingMode === 'base' ? '#6366f1' : (branding.primary_color ? `shared: ${branding.primary_color}` : '#6366f1')}
            onChange={(v) => setModeBrand({ primary_color: v })}
          />
          <ColorField
            label="Surface color"
            value={modeBrand.surface_color || ''}
            swatchFallback={brandingMode === 'base' ? '#ffffff' : (branding.surface_color || '#ffffff')}
            placeholder={brandingMode === 'base' ? '#ffffff' : (branding.surface_color ? `shared: ${branding.surface_color}` : '#ffffff')}
            onChange={(v) => setModeBrand({ surface_color: v })}
          />
          <ColorField
            label="Text color"
            value={modeBrand.text_color || ''}
            swatchFallback={brandingMode === 'base' ? '#1a1a2e' : (branding.text_color || '#1a1a2e')}
            placeholder={brandingMode === 'base' ? 'auto (contrast)' : (branding.text_color ? `shared: ${branding.text_color}` : 'auto (contrast)')}
            onChange={(v) => setModeBrand({ text_color: v })}
          />
          <div>
            <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Border radius</label>
            <input
              value={modeBrand.border_radius || ''}
              onChange={(e) => setModeBrand({ border_radius: e.target.value })}
              placeholder={brandingMode === 'base' ? '12px' : (branding.border_radius ? `shared: ${branding.border_radius}` : '12px')}
              className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs font-mono text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
            />
          </div>
        </div>
        {brandingMode === 'base' && (
          <div className="grid grid-cols-2 gap-3 mt-3">
            <div>
              <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Font family (both themes)</label>
              <input value={branding.font_family || ''} onChange={e => setBranding({...branding, font_family: e.target.value})} placeholder="Inter, sans-serif" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            </div>
            <div>
              <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Logo URL</label>
              <input value={branding.logo_url || ''} onChange={e => setBranding({...branding, logo_url: e.target.value})} placeholder="https://app.example.com/logo.png" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            </div>
          </div>
        )}
        <p className="mt-2 text-[10px] text-text-muted">Button text color is auto-derived from contrast when unset. The preview follows the current theme.</p>
      </div>

      <div className="grid grid-cols-2 gap-3 pt-3 border-t border-surface-2">
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Access token lifetime (s)</label>
          <input type="number" min={300} max={86400} value={accessTokenLifetime} onChange={e => setAccessTokenLifetime(Number(e.target.value))} className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary focus:border-brand-accent focus:outline-none" />
          <p className="mt-1 text-[10px] text-text-muted">5 min – 24 hours</p>
        </div>
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Refresh token lifetime (s)</label>
          <input type="number" min={3600} max={7776000} value={refreshTokenLifetime} onChange={e => setRefreshTokenLifetime(Number(e.target.value))} className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary focus:border-brand-accent focus:outline-none" />
          <p className="mt-1 text-[10px] text-text-muted">1 hour – 90 days</p>
        </div>
      </div>
    </>
  )
}
