// Visual Token Builder — per-API-key custom data editor.
//
// Thin wrapper around ClaimPolicyEditor: it adds the API-key context
// strip, the REPLACE-semantics banner and the fifth `api_key_field`
// source on top of the shared editor.

import { Sparkles } from 'lucide-react'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { ClaimPolicyEditor } from './ClaimPolicyEditor'
import {
  API_KEY_FIELD_PICKER,
  API_KEY_FIELD_SOURCE,
  BASE_SOURCES,
  USER_FIELD_PICKER,
} from './claimPolicyConfig'

interface ApiKeyData {
  key_id: string
  user_id: string
  user_email: string
  name: string
  description: string | null
  key_prefix: string
  scopes: string[]
  tier: string | null
  is_active: boolean
  allowed_ips: string[]
}

interface ApiKeyClaimsTabProps {
  keyId: string
  keyName: string
  onClose: () => void
}

export function ApiKeyClaimsTab({ keyId, keyName, onClose }: ApiKeyClaimsTabProps) {
  // ----- Load API key details (context strip) -----
  const { data: keyData } = useApiQuery<ApiKeyData | null>(
    queryKeys.apiKeys.adminDetail(keyId),
    `/api/admin/keys/${encodeURIComponent(keyId)}`,
    { enabled: !!keyId },
  )

  const contextStrip = keyData ? (
    <div className="flex-shrink-0 border-b border-surface-2 bg-nested-panel px-6 py-3" data-testid="api-key-context-strip">
      <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-text-muted">
        API key
      </p>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px]">
        <span className="font-mono text-text-secondary">
          <span className="text-text-muted">name:</span> {keyData.name}
        </span>
        <span className="font-mono text-text-secondary">
          <span className="text-text-muted">prefix:</span> {keyData.key_prefix}
        </span>
        <span className="font-mono text-text-secondary">
          <span className="text-text-muted">scopes:</span> [{keyData.scopes.join(', ')}]
        </span>
        {keyData.tier && (
          <span className="font-mono text-text-secondary">
            <span className="text-text-muted">tier:</span> {keyData.tier}
          </span>
        )}
      </div>
    </div>
  ) : undefined

  const topBanner = (
    <div className="flex-shrink-0 border-b border-surface-2 bg-brand-cool/5 px-6 py-3" data-testid="api-key-policy-banner">
      <div className="flex items-start gap-2 text-[11px] text-brand-cool">
        <Sparkles size={14} className="mt-0.5 shrink-0" />
        <p>
          API key policies <strong>replace</strong> the default rule set — your
          custom claims are the only extras in the token. To emit RBAC roles or
          permissions, add them via the templates below or the form.
        </p>
      </div>
    </div>
  )

  return (
    <ClaimPolicyEditor
      onClose={onClose}
      queryKey={queryKeys.apiKeys.claimPolicyPrefix}
      policyUrl={`/api/admin/api-keys/${encodeURIComponent(keyId)}/claim-policy`}
      subjectName={keyName}
      subjectId={keyId}
      testIds={{
        modal: 'api-key-claim-policy-modal',
        customBadge: 'api-key-claim-policy-custom-badge',
        defaultBadge: 'api-key-claim-policy-default-badge',
        error: 'api-key-claim-policy-error',
        resetBtn: 'api-key-claim-policy-reset-btn',
        emptyState: 'api-key-claim-policy-empty-state',
        addBtn: 'api-key-claim-policy-add-btn',
        ruleCard: 'api-key-claim-rule-card',
        ruleClaimName: 'api-key-rule-claim-name',
        ruleRemoveBtn: 'api-key-rule-remove-btn',
        addConfirmBtn: 'api-key-claim-policy-add-confirm-btn',
        unsavedBanner: 'api-key-claim-policy-unsaved-banner',
        revertBtn: 'api-key-claim-policy-revert-btn',
        saveBtn: 'api-key-claim-policy-save-btn',
        nameInput: 'api-key-claim-name-input',
        nameStatus: 'api-key-claim-name-status',
        counter: 'api-key-claim-policy-counter',
        source: (id) => `api-key-source-${id}`,
        target: (id) => `api-key-target-${id}`,
        sourceConfig: (key) => `api-key-source-config-${key.replace(/_/g, '-')}`,
      }}
      sources={[...BASE_SOURCES, API_KEY_FIELD_SOURCE]}
      sourceConfigPickers={[USER_FIELD_PICKER, API_KEY_FIELD_PICKER]}
      sourceGridClassName="grid-cols-2 gap-1.5 sm:grid-cols-3 lg:grid-cols-5"
      sourceHelpText="Choose where the system should look to find this data. 'From API key' reads from this key's record (name, tier, scopes)."
      claimNamePlaceholder="e.g. tenant_id, api_key_tier, or https://yourapp.com/claims/field_name"
      emptyStateHint="The token only has the standard fields above. Add custom data like API key tier or scopes."
      scopePlaceholder="e.g. read, write (optional)"
      scopeHelpText="Leave empty to always include this data. Type a scope name to only include it when the API key has that scope."
      showCounter
      rulesListTestId="api-key-claim-rules-list"
      extraHeaderBadge={
        <span className="inline-flex items-center gap-1 rounded-lg bg-brand-cool/10 px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-brand-cool">
          API Key
        </span>
      }
      contextStrip={contextStrip}
      topBanner={topBanner}
      templatePicker={{ testPrefix: 'api-key-claim-template' }}
    />
  )
}
