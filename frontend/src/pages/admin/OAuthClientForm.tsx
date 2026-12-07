// Create/edit modal for an OAuth client. Owns the wizard, form state,
// validation and the create-success screen; the page only decides when
// to open it and refreshes the list through `onSaved`.

import { useState } from 'react'
import {
  AlertTriangle, ArrowLeft, ArrowRight, CheckCircle2, ChevronDown,
  ChevronRight, ExternalLink, Save, X,
} from 'lucide-react'
import { api } from '../../lib/api'
import { cn } from '../../lib/utils'
import { Banner } from '../../components/shared/Banner'
import { CopyButton } from '../../components/shared/CopyButton'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { notify } from '../../stores/toastStore'
import { ClientSnippetsList } from './ClientSnippetsList'
import { AdvancedSection } from './OAuthClientAdvancedSection'
import { GrantTypesField, IdentityFields } from './OAuthClientFields'
import { SecuritySection } from './OAuthClientSecuritySection'
import {
  TEMPLATES,
  friendlyError,
  type AuthMethod,
  type GrantType,
  type OAuthClient,
  type Template,
} from './oauthClientConfig'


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
          <IconButton
            variant="ghost"
            onClick={onClose}
            className="rounded-lg p-1.5 hover:bg-surface-2 hover:text-text-secondary"
            aria-label="Close"
          >
            <X size={16} />
          </IconButton>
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
                  <Button
                    key={step.num}
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => step.num <= wizardStep && setWizardStep(step.num)}
                    disabled={step.num > wizardStep}
                    className={cn(
                      'min-h-0 gap-1.5 px-0 py-0 text-[11px] font-medium hover:bg-transparent',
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
                  </Button>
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
                  <Button
                    key={t.id}
                    type="button"
                    variant="ghost"
                    onClick={() => { applyTemplate(t); setWizardStep(2); }}
                    data-testid={`template-${t.id}`}
                    className={cn(
                      'flex h-auto min-h-0 flex-col items-start justify-start gap-2 rounded-xl border bg-transparent p-4 text-left hover:bg-transparent',
                      selectedTemplate === t.id
                        ? 'border-brand-accent bg-brand-wash shadow-glow-accent/20 hover:bg-brand-wash'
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
                  </Button>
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
            <IdentityFields
              name={name}
              setName={setName}
              description={description}
              setDescription={setDescription}
              formErrors={formErrors}
              setFormErrors={setFormErrors}
            />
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
                <IdentityFields
                  name={name}
                  setName={setName}
                  description={description}
                  setDescription={setDescription}
                  formErrors={formErrors}
                  setFormErrors={setFormErrors}
                />
                <GrantTypesField
                  grantTypes={grantTypes}
                  toggleGrantType={toggleGrantType}
                  error={formErrors.grant_types}
                />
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
                  showGrantTypes={false}
                />
              </div>
            </div>
          )}

          {/* Advanced (collapsible) */}
          <Button type="button" variant="ghost" size="sm" onClick={() => setShowAdvanced(!showAdvanced)} className="mb-5 min-h-0 w-full justify-start gap-1.5 px-0 py-0 text-xs font-medium text-text-muted hover:bg-transparent hover:text-text-secondary" icon={showAdvanced ? <ChevronDown size={14} /> : <ChevronRight size={14} />}>
            Advanced: branding, scopes, token lifetimes
          </Button>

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
              <Button type="button" variant="secondary" className="flex-1" onClick={prevStep} disabled={wizardStep === 1} icon={<ArrowLeft size={14} />}>
                Back
              </Button>
              <Button type="button" variant="secondary" className="flex-1" onClick={nextStep} disabled={!canGoNext() || wizardStep === 4}>
                Next <ArrowRight size={14} />
              </Button>
              <Button
                type="button"
                className="flex-1"
                onClick={handleSubmit}
                disabled={wizardStep !== 4 || !checkFormValid()}
                loading={saving}
                data-testid="create-client-submit"
                icon={<Save size={16} />}
              >
                Create
              </Button>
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
              <Button type="button" variant="secondary" className="flex-1" onClick={onClose}>Cancel</Button>
              <Button type="button" className="flex-1" onClick={handleSubmit} loading={saving} data-testid="update-client-submit" icon={<Save size={16} />}>
                Update
              </Button>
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
                <Button className="flex-1" onClick={() => { setShowSuccess(false); onClose() }}>
                  Done
                </Button>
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

