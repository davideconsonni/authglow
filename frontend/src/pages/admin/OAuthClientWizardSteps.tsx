import { AlertTriangle, CheckCircle2 } from 'lucide-react'
import { cn } from '../../lib/utils'
import { Button } from '../../components/ui/Button'
import { AdvancedSection } from './OAuthClientAdvancedSection'
import { IdentityFields } from './OAuthClientFields'
import { SecuritySection } from './OAuthClientSecuritySection'
import { TEMPLATES } from './oauthClientConfig'
import type { OAuthClientFormModel } from './useOAuthClientForm'

export function OAuthClientWizardSteps({ model }: { model: OAuthClientFormModel }) {
  const {
    editClientId, showSuccess, wizardStep,
    applyTemplate, setWizardStep, selectedTemplate,
    showBreakingChangeWarning,
    name, setName, description, setDescription, formErrors, setFormErrors,
    grantTypes, toggleGrantType, isConfidential, setIsConfidential,
    authMethod, setAuthMethod, setRequirePkce,
    publicJwkText, setPublicJwkText, publicJwkError, setPublicJwkError,
    showRedirectUris, showLogoutUris, redirectUris,
    updateRedirectUri, removeRedirectUri, addRedirectUri,
    allowedPostLogoutRedirectUris, updateLogoutUri, removeLogoutUri, addLogoutUri,
    requirePkce, requireConsent, setRequireConsent, dpopBound, setDpopBound,
    allowedScopes, setAllowedScopes, homepageUri, setHomepageUri,
    logoUri, setLogoUri, termsUri, setTermsUri, privacyUri, setPrivacyUri,
    brandingMode, setBrandingMode, modeBrand, setModeBrand, branding, setBranding,
    accessTokenLifetime, setAccessTokenLifetime,
    refreshTokenLifetime, setRefreshTokenLifetime,
  } = model

  return (
    <>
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
    </>
  )
}
