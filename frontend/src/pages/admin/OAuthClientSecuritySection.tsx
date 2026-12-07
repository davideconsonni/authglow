import { Trash2 } from 'lucide-react'
import { FieldError } from '../../components/shared/FieldError'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { cn } from '../../lib/utils'
import type { AuthMethod, GrantType } from './oauthClientConfig'
import { GrantTypesField } from './OAuthClientFields'

export interface SecuritySectionProps {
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
  showGrantTypes?: boolean
}

export function SecuritySection(props: SecuritySectionProps) {
  const {
    grantTypes, toggleGrantType, formErrors, isConfidential, setIsConfidential,
    authMethod, setAuthMethod, setRequirePkce, editClientId, publicJwkText,
    setPublicJwkText, publicJwkError, setPublicJwkError, setFormErrors,
    showRedirectUris, showLogoutUris, redirectUris, updateRedirectUri,
    removeRedirectUri, addRedirectUri, allowedPostLogoutRedirectUris,
    updateLogoutUri, removeLogoutUri, addLogoutUri, requirePkce, requireConsent,
    setRequireConsent, dpopBound, setDpopBound, showGrantTypes = true,
  } = props

  return (
    <div className="rounded-xl border border-surface-2 bg-nested-panel p-4 space-y-4">
      {showGrantTypes && (
        <GrantTypesField
          grantTypes={grantTypes}
          toggleGrantType={toggleGrantType}
          error={formErrors.grant_types}
        />
      )}

      <div>
        <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Client type</label>
        <div className="flex gap-1.5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => { setIsConfidential(true); setAuthMethod('client_secret_basic') }}
            data-testid="client-type-confidential"
            className={cn(
              'min-h-0 flex-1 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium',
              isConfidential ? 'border-brand-accent bg-brand-wash text-brand-accent hover:bg-brand-wash' : 'border-surface-2 text-text-muted hover:bg-surface-1'
            )}
          >
            Confidential
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => { setIsConfidential(false); setAuthMethod('none'); setRequirePkce(true) }}
            data-testid="client-type-public"
            className={cn(
              'min-h-0 flex-1 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium',
              !isConfidential ? 'border-brand-accent bg-brand-wash text-brand-accent hover:bg-brand-wash' : 'border-surface-2 text-text-muted hover:bg-surface-1'
            )}
          >
            Public
          </Button>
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
                {redirectUris.length > 1 && <IconButton type="button" variant="danger" onClick={() => removeRedirectUri(i)} aria-label={`Remove redirect URI ${i + 1}`} className="shrink-0 hover:bg-transparent"><Trash2 size={12} /></IconButton>}
              </div>
            ))}
          </div>
          <Button type="button" variant="ghost" size="sm" onClick={addRedirectUri} className="mt-1.5 min-h-0 gap-0 px-0 py-0 text-[11px] font-medium text-brand-accent hover:bg-transparent hover:text-brand-cool">+ Add URI</Button>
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
                {allowedPostLogoutRedirectUris.length > 1 && <IconButton type="button" variant="danger" onClick={() => removeLogoutUri(i)} aria-label={`Remove logout URI ${i + 1}`} className="shrink-0 hover:bg-transparent"><Trash2 size={12} /></IconButton>}
              </div>
            ))}
          </div>
          <Button type="button" variant="ghost" size="sm" onClick={addLogoutUri} className="mt-1.5 min-h-0 gap-0 px-0 py-0 text-[11px] font-medium text-brand-accent hover:bg-transparent hover:text-brand-cool">+ Add URI</Button>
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
