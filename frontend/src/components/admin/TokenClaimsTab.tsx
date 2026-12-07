// Visual Token Builder — per-OAuth2-client custom data editor.
//
// Thin wrapper around ClaimPolicyEditor: only the endpoint, the
// OAuth-client copy and the testids are specific to this tab.

import { ClaimPolicyEditor } from './ClaimPolicyEditor'
import { queryKeys } from '../../lib/queryKeys'
import { USER_FIELD_PICKER } from './claimPolicyConfig'

interface TokenClaimsTabProps {
  clientId: string
  clientName: string
  onClose: () => void
}

export function TokenClaimsTab({ clientId, clientName, onClose }: TokenClaimsTabProps) {
  return (
    <ClaimPolicyEditor
      onClose={onClose}
      queryKey={queryKeys.oauthClients.claimPolicyPrefix}
      policyUrl={`/api/admin/oauth-clients/${encodeURIComponent(clientId)}/claim-policy`}
      subjectName={clientName}
      subjectId={clientId}
      testIds={{
        modal: 'claim-policy-modal',
        customBadge: 'claim-policy-custom-badge',
        defaultBadge: 'claim-policy-default-badge',
        error: 'banner',
        resetBtn: 'claim-policy-reset-btn',
        emptyState: 'claim-policy-empty-state',
        addBtn: 'claim-policy-add-btn',
        ruleCard: 'claim-rule-card',
        ruleClaimName: 'rule-claim-name',
        ruleRemoveBtn: 'rule-remove-btn',
        addConfirmBtn: 'claim-policy-add-confirm-btn',
        unsavedBanner: 'claim-policy-unsaved-banner',
        revertBtn: 'claim-policy-revert-btn',
        saveBtn: 'claim-policy-save-btn',
        nameInput: 'claim-name-input',
        nameStatus: 'claim-name-status',
      }}
      sourceConfigPickers={[USER_FIELD_PICKER]}
      sourceGridClassName="grid-cols-2 gap-1.5 sm:grid-cols-4"
      claimNamePlaceholder="e.g. tenant_id, subscription_level, or https://yourapp.com/claims/field_name"
      emptyStateHint="The token only has the standard fields above. Add custom data like tenant ID or subscription level."
      scopePlaceholder="e.g. profile, email (optional)"
      scopeHelpText="Leave empty to always include this data. Type a scope name to only include it when the user approves that permission."
      templatePicker={{ excludeSources: ['api_key_field'] }}
    />
  )
}
