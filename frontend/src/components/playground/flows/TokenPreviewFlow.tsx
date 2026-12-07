import {
  STEPS,
  buildApiKeyPreviewPayload,
  buildClientPreviewPayload,
} from './tokenPreviewPayload'

// Token Preview - shows what an access token will carry for a
// given OAuth client OR API key and scope set, without
// actually issuing the token. Uses the same ``build_claims``
// logic as the backend ``ClaimPolicyService``, mirrored
// client-side so the admin sees the wire-shape preview in
// real time.
//
// Information-design notes (same principles as the admin
// tabs): preview-first, namespacing validation inline, no
// fake data - every value the admin sees is the literal
// output of the rule that produces it.

import { useMemo, useState } from 'react'
import { Check, Loader2, Sparkles, User, Building2, Key } from 'lucide-react'
import { useApiQuery } from '../../../hooks/useApi'
import { queryKeys } from '../../../lib/queryKeys'
import { useAuth } from '../../../hooks/useAuth'
import { cn } from '../../../lib/utils'
import { FlowStepper } from '../FlowStepper'
import { ScopePicker } from '../../shared/ScopePicker'
import type { ApiKey, ClaimPolicyResponse, OAuthClient, TokenKind } from './tokenPreviewPayload'


export function TokenPreviewFlow() {
  const { user } = useAuth()
  const [currentStep, setCurrentStep] = useState('pick')
  const [completed, setCompleted] = useState<string[]>([])
  const [tokenKind, setTokenKind] = useState<TokenKind>('client')
  const [selectedClientId, setSelectedClientId] = useState<string>('')
  const [selectedKeyId, setSelectedKeyId] = useState<string>('')
  const [scopesText, setScopesText] = useState('openid profile email')

  // OAuth clients list
  const { data: clientsData, isLoading: clientsLoading } = useApiQuery<{
    items?: OAuthClient[]
  } | OAuthClient[]>(
    queryKeys.oauthClients.list,
    '/api/oauth-clients',
  )
  const clients: OAuthClient[] = Array.isArray(clientsData)
    ? clientsData
    : (clientsData as { items?: OAuthClient[] } | undefined)?.items ?? []

  // API keys list
  const { data: keysData, isLoading: keysLoading } = useApiQuery<{
    items?: ApiKey[]
  } | ApiKey[]>(
    queryKeys.apiKeys.previewList,
    '/api/admin/keys',
  )
  const keys: ApiKey[] = Array.isArray(keysData)
    ? keysData
    : (keysData as { items?: ApiKey[] } | undefined)?.items ?? []

  // Claim policy for the selected token. The endpoint differs
  // by token kind (one per OAuth client, one per API key).
  const policyEndpoint = tokenKind === 'client'
    ? (selectedClientId
        ? `/api/admin/oauth-clients/${encodeURIComponent(selectedClientId)}/claim-policy`
        : null)
    : (selectedKeyId
        ? `/api/admin/api-keys/${encodeURIComponent(selectedKeyId)}/claim-policy`
        : null)

  const {
    data: policy,
    isLoading: policyLoading,
  } = useApiQuery<ClaimPolicyResponse | null>(
    queryKeys.claimPolicies.preview(tokenKind, tokenKind === 'client' ? selectedClientId : selectedKeyId),
    policyEndpoint ?? '',
    { enabled: !!policyEndpoint },
  )

  const selectedClient = clients.find(c => c.client_id === selectedClientId)
  const selectedKey = keys.find(k => k.key_id === selectedKeyId)
  const scopes = scopesText.trim().split(/\s+/).filter(Boolean)

  // User's RBAC context - for the preview, we use the
  // currently-logged-in admin's roles (mocked since the
  // playground does not fetch the user role list). In a real
  // issuance the user is the resource owner; in the playground
  // we use whatever we have.
  const userContext = useMemo(() => ({
    roles: ['admin', 'developer'],
    permissions: ['users.read', 'users.write', 'api_keys.read'],
  }), [])

  const previewPayload = useMemo(() => {
    if (!policy) return {}
    return tokenKind === 'client'
      ? buildClientPreviewPayload(policy.rules, scopes, userContext)
      : buildApiKeyPreviewPayload(policy.rules, scopes, userContext)
  }, [policy, scopes, userContext, tokenKind])

  const handleSelectKind = (kind: TokenKind) => {
    setTokenKind(kind)
    setSelectedClientId('')
    setSelectedKeyId('')
    setCurrentStep('pick')
    setCompleted([])
  }

  const handleSelectSubject = (id: string) => {
    if (tokenKind === 'client') {
      setSelectedClientId(id)
    } else {
      setSelectedKeyId(id)
    }
    setCurrentStep('preview')
    setCompleted(['pick'])
  }

  const handleReset = () => {
    setCurrentStep('pick')
    setCompleted([])
    setSelectedClientId('')
    setSelectedKeyId('')
  }

  return (
    <div className="space-y-4" data-testid="token-preview-flow">
      <FlowStepper steps={STEPS} currentStep={currentStep} completedSteps={completed} />

      {currentStep === 'pick' && (
        <div className="space-y-3">
          <p className="text-xs text-text-muted">
            Pick a token type, then the OAuth client or API key whose
            namespaced custom claims you want to preview.
          </p>

          {/* ----- Token kind picker ----- */}
          <div className="grid grid-cols-2 gap-2" data-testid="token-kind-picker">
            <button
              onClick={() => handleSelectKind('client')}
              data-testid="token-kind-client-btn"
              className={cn(
                'flex flex-col items-start gap-1.5 rounded-xl border p-3 text-left transition-all',
                tokenKind === 'client'
                  ? 'border-brand-accent bg-brand-wash text-brand-accent'
                  : 'border-surface-2 bg-surface-1 text-text-secondary hover:border-surface-3',
              )}
            >
              <div className="flex w-full items-center justify-between">
                <Building2 size={16} />
                {tokenKind === 'client' && <Check size={12} />}
              </div>
              <span className="text-xs font-semibold">OAuth Client</span>
              <span className="text-[10px] text-text-muted">Saved policy REPLACES the default first-party rules.</span>
            </button>
            <button
              onClick={() => handleSelectKind('api_key')}
              data-testid="token-kind-api-key-btn"
              className={cn(
                'flex flex-col items-start gap-1.5 rounded-xl border p-3 text-left transition-all',
                tokenKind === 'api_key'
                  ? 'border-brand-accent bg-brand-wash text-brand-accent'
                  : 'border-surface-2 bg-surface-1 text-text-secondary hover:border-surface-3',
              )}
            >
              <div className="flex w-full items-center justify-between">
                <Key size={16} />
                {tokenKind === 'api_key' && <Check size={12} />}
              </div>
              <span className="text-xs font-semibold">API Key</span>
              <span className="text-[10px] text-text-muted">Saved policy MERGES with the default first-party rules.</span>
            </button>
          </div>

          {/* ----- Subject list (filtered by token kind) ----- */}
          {tokenKind === 'client' && (
            <>
              {clientsLoading && (
                <div className="flex items-center gap-2 text-text-muted">
                  <Loader2 size={14} className="animate-spin" />
                  <span className="text-xs">Loading clients…</span>
                </div>
              )}
              {!clientsLoading && clients.length === 0 && (
                <div className="rounded-xl border border-dashed border-surface-2 bg-nested-panel p-6 text-center text-xs text-text-muted">
                  No OAuth clients configured yet. Create one first.
                </div>
              )}
              {!clientsLoading && clients.length > 0 && (
                <div className="grid gap-2 sm:grid-cols-2" data-testid="token-preview-clients">
                  {clients.map(c => {
                    const displayName = c.client_name || c.name || c.client_id
                    const active = c.client_id === selectedClientId
                    return (
                      <button
                        key={c.client_id}
                        onClick={() => handleSelectSubject(c.client_id)}
                        data-testid={`preview-client-${c.client_id}`}
                        className={cn(
                          'flex flex-col items-start gap-1 rounded-xl border p-3 text-left transition-all',
                          active
                            ? 'border-brand-accent bg-brand-wash'
                            : 'border-surface-2 bg-surface-1 hover:border-surface-3',
                        )}
                      >
                        <div className="flex w-full items-center justify-between">
                          <span className="text-sm font-semibold text-text-primary">{displayName}</span>
                          {active && <Check size={14} className="text-brand-accent" />}
                        </div>
                        <code className="text-[10px] font-mono text-text-muted">{c.client_id}</code>
                      </button>
                    )
                  })}
                </div>
              )}
            </>
          )}

          {tokenKind === 'api_key' && (
            <>
              {keysLoading && (
                <div className="flex items-center gap-2 text-text-muted">
                  <Loader2 size={14} className="animate-spin" />
                  <span className="text-xs">Loading keys…</span>
                </div>
              )}
              {!keysLoading && keys.length === 0 && (
                <div className="rounded-xl border border-dashed border-surface-2 bg-nested-panel p-6 text-center text-xs text-text-muted">
                  No API keys configured yet. Create one first.
                </div>
              )}
              {!keysLoading && keys.length > 0 && (
                <div className="grid gap-2 sm:grid-cols-2" data-testid="token-preview-keys">
                  {keys.map(k => {
                    const active = k.key_id === selectedKeyId
                    return (
                      <button
                        key={k.key_id}
                        onClick={() => handleSelectSubject(k.key_id)}
                        data-testid={`preview-key-${k.key_id}`}
                        className={cn(
                          'flex flex-col items-start gap-1 rounded-xl border p-3 text-left transition-all',
                          active
                            ? 'border-brand-accent bg-brand-wash'
                            : 'border-surface-2 bg-surface-1 hover:border-surface-3',
                        )}
                      >
                        <div className="flex w-full items-center justify-between">
                          <span className="text-sm font-semibold text-text-primary">{k.name}</span>
                          {active && <Check size={14} className="text-brand-accent" />}
                        </div>
                        <code className="text-[10px] font-mono text-text-muted">{k.key_prefix}</code>
                        {k.tier && (
                          <span className="rounded bg-surface-2 px-1.5 py-0.5 text-[10px] font-mono text-text-secondary">
                            tier: {k.tier}
                          </span>
                        )}
                      </button>
                    )
                  })}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {currentStep === 'preview' && (
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[11px] font-semibold text-text-primary">
                {tokenKind === 'client'
                  ? (selectedClient?.client_name || selectedClient?.name || selectedClientId)
                  : (selectedKey?.name || selectedKeyId)}
              </p>
              <p className="text-[10px] font-mono text-text-muted">
                {tokenKind === 'client' ? selectedClientId : selectedKeyId}
              </p>
            </div>
            <button
              onClick={handleReset}
              className="text-[10px] text-text-muted hover:text-text-secondary"
            >
              ← Pick a different token
            </button>
          </div>

          {/* Scopes input */}
          <div>
            <label className="mb-1 block text-[10px] font-semibold text-text-muted uppercase">
              Scopes
            </label>
            <ScopePicker value={scopesText} onChange={setScopesText} placeholder="Add custom scope" testId="preview-scopes" />
            <p className="mt-1 text-[10px] text-text-muted">
              Claims gated by a <code className="font-mono">required_scope</code> are only emitted when the matching scope is present.
            </p>
          </div>

          {/* Status: custom vs default + merge hint for API keys */}
          {policy && (
            <div className="flex flex-wrap items-center gap-2">
              {policy.is_custom ? (
                <span className="inline-flex items-center gap-1 rounded-lg bg-semantic-info/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-semantic-info">
                  <Sparkles size={10} /> Custom policy
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-lg bg-surface-2 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-text-muted">
                  Default rules
                </span>
              )}
              {tokenKind === 'api_key' && (
                <span className="inline-flex items-center gap-1 rounded-lg bg-semantic-info/5 px-2 py-0.5 text-[10px] text-semantic-info" data-testid="merge-hint">
                  merge with default
                </span>
              )}
              <span className="text-[10px] text-text-muted">{policy.rules.length} rules</span>
            </div>
          )}

          {/* Preview payload */}
          {policyLoading && (
            <div className="flex items-center gap-2 text-text-muted">
              <Loader2 size={14} className="animate-spin" />
              <span className="text-xs">Loading policy…</span>
            </div>
          )}

          {!policyLoading && policy && (
            <div className="rounded-xl border border-surface-2 bg-nested-panel p-3" data-testid="preview-payload-panel">
              <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-text-muted">
                What the access token will carry
              </p>
              <pre className="max-h-72 overflow-y-auto rounded-lg border border-surface-2 bg-bg-primary p-3 font-mono text-[11px] leading-relaxed text-text-primary">
                <code data-testid="preview-payload-json">
                  {JSON.stringify(previewPayload, null, 2)}
                </code>
              </pre>
              {Object.keys(previewPayload).length === 0 && (
                <p className="mt-2 text-[10px] text-text-muted">
                  No custom claims will be emitted with these scopes. The token carries only the standard JWT claims.
                </p>
              )}
              <p className="mt-2 text-[10px] text-text-muted">
                The token also carries the standard JWT claims (iss, sub, aud, exp, iat, jti, scope, email) - managed by the JWT service.
              </p>
            </div>
          )}
        </div>
      )}

      {/* Use my session - convenience button to seed the
          preview with the admin's own claims (so the namespaced
          RBAC role / permission claims have a concrete value). */}
      <div className="border-t border-surface-2 pt-3">
        <p className="flex items-center gap-1.5 text-[10px] text-text-muted">
          <User size={10} />
          Logged in as <span className="font-mono text-text-secondary">{user?.email ?? '—'}</span>.
          {' '}RBAC role names shown in the preview are placeholder values for the admin role.
        </p>
      </div>
    </div>
  )
}
