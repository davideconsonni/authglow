/** Claim-policy domain types shared by the editors and the token preview. */

export type ClaimSource =
  | 'user_field'
  | 'rbac_roles'
  | 'rbac_permissions'
  | 'static'
  | 'jwt_meta'
  | 'api_key_field'

export type ClaimTarget = 'access_token' | 'id_token' | 'userinfo'

export interface ClaimSourceConfig {
  user_field?: string | null
  value?: unknown
  jwt_meta?: string | null
  api_key_field?: string | null
}

export interface ClaimRulePayload {
  claim_name: string
  source: ClaimSource
  source_config: ClaimSourceConfig
  include_in: ClaimTarget[]
  required_scope?: string | null
  description?: string | null
}

export interface ClaimPolicyResponse {
  client_id: string
  is_custom: boolean
  rules: ClaimRulePayload[]
  default_rules: ClaimRulePayload[]
  updated_at?: string | null
}
