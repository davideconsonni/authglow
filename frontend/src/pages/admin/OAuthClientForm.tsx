// Create/edit modal for an OAuth client. Owns the wizard, form state,
// validation and the create-success screen; the page only decides when
// to open it and refreshes the list through `onSaved`.

import {
  ArrowLeft, ArrowRight, CheckCircle2, ChevronDown,
  ChevronRight, ExternalLink, Save, X,
} from 'lucide-react'
import { cn } from '../../lib/utils'
import { Banner } from '../../components/shared/Banner'
import { CopyButton } from '../../components/shared/CopyButton'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { ClientSnippetsList } from './ClientSnippetsList'
import { ClientResourceGrants } from '../../components/admin/ClientResourceGrants'
import { AdvancedSection } from './OAuthClientAdvancedSection'
import { GrantTypesField, IdentityFields } from './OAuthClientFields'
import { SecuritySection } from './OAuthClientSecuritySection'
import type { OAuthClient } from './oauthClientConfig'
import { useOAuthClientForm } from './useOAuthClientForm'
import { OAuthClientWizardSteps } from './OAuthClientWizardSteps'


export interface OAuthClientFormProps {
  /** `null` opens the create wizard; a client opens edit mode. */
  client: OAuthClient | null
  onClose: () => void
  onSaved: () => unknown
}

export function OAuthClientForm({ client, onClose, onSaved }: OAuthClientFormProps) {
  const model = useOAuthClientForm(client, onClose, onSaved)
  const {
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
    checkFormValid,
    nextStep, prevStep, canGoNext,
    handleSubmit,
    showRedirectUris,
    showLogoutUris,
  } = model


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
                      'min-h-0 gap-1.5 px-0 py-0 text-xs font-medium hover:bg-transparent',
                      step.num === wizardStep
                        ? 'text-brand-accent'
                        : step.num < wizardStep
                        ? 'text-semantic-success'
                        : 'text-text-muted cursor-not-allowed'
                    )}
                    aria-current={step.num === wizardStep ? 'step' : undefined}
                  >
                    <span className={cn(
                      'flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold',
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
          <OAuthClientWizardSteps model={model} />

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
              <ClientResourceGrants clientId={editClientId} />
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

