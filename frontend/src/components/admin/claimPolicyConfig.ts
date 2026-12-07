// Shared types, constants and user-facing copy for the claim-policy
// editors. Kept out of the component file so the latter only exports a
// component (React Fast Refresh requirement).

import type { ReactNode } from 'react'
import { Database, KeyRound, Lock, Shield, User, type LucideIcon } from 'lucide-react'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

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

export interface ClaimSourceOption {
  id: ClaimSource
  label: string
  description: string
  icon: LucideIcon
}

export interface ClaimFieldOption {
  value: string
  label: string
  desc: string
}

export interface ClaimSourceConfigPicker {
  source: ClaimSource
  configKey: 'user_field' | 'api_key_field'
  label: string
  emptyLabel: string
  options: ClaimFieldOption[]
  errorMessage: string
}

export interface ClaimPolicyEditorTestIds {
  modal: string
  customBadge: string
  defaultBadge: string
  error: string
  resetBtn: string
  emptyState: string
  addBtn: string
  ruleCard: string
  ruleClaimName: string
  ruleRemoveBtn: string
  addConfirmBtn: string
  unsavedBanner: string
  revertBtn: string
  saveBtn: string
  nameInput: string
  nameStatus: string
  /** Only rendered when set (used by the API-key tab). */
  counter?: string
  source?: (id: ClaimSource) => string
  target?: (id: ClaimTarget) => string
  sourceConfig?: (key: 'user_field' | 'api_key_field' | 'static') => string
}

export interface ClaimPolicyEditorProps {
  onClose: () => void
  queryKey: string[]
  policyUrl: string
  subjectName: string
  subjectId: string
  testIds: ClaimPolicyEditorTestIds
  claimNamePlaceholder: string
  emptyStateHint: string
  scopePlaceholder: string
  scopeHelpText: string
  sources?: ClaimSourceOption[]
  sourceConfigPickers?: ClaimSourceConfigPicker[]
  sourceGridClassName?: string
  sourceHelpText?: string
  /** Render the "N custom rules" counter next to the section title. */
  showCounter?: boolean
  /** data-testid for the rules list wrapper (optional). */
  rulesListTestId?: string
  /** Extra badge in the modal header (e.g. "API Key"). */
  extraHeaderBadge?: ReactNode
  /** Context strip rendered under the header (e.g. API-key details). */
  contextStrip?: ReactNode
  /** Banner rendered under the header (e.g. REPLACE semantics). */
  topBanner?: ReactNode
  templatePicker?: {
    excludeSources?: ClaimSource[]
    testPrefix?: string
  }
}

// ---------------------------------------------------------------------------
// Shared constants
// ---------------------------------------------------------------------------

// Standard fields always present in the token.
export const STANDARD_FIELDS = [
  { name: 'sub', description: 'User ID', example: '"user_abc123"' },
  { name: 'aud', description: 'App ID', example: '"my-app"' },
  { name: 'exp', description: 'Expires', example: '1735689600' },
  { name: 'iat', description: 'Issued at', example: '1735686000' },
  { name: 'iss', description: 'Issuer', example: '"https://auth.example.com"' },
  { name: 'jti', description: 'Token ID', example: '"tok_xyz789"' },
  { name: 'scope', description: 'Scopes', example: '"openid profile email"' },
]

// Reserved claims the JWT service manages automatically.
export const RESERVED_CLAIMS = new Set<string>([
  'iss', 'sub', 'aud', 'exp', 'iat', 'jti', 'nbf', 'azp', 'cnf', 'token_type',
])

// Standard OIDC claim names.
export const OIDC_STANDARD_CLAIMS = new Set<string>([
  'iss', 'sub', 'aud', 'exp', 'iat', 'jti', 'nbf', 'azp', 'cnf',
  'name', 'given_name', 'family_name', 'middle_name', 'nickname',
  'preferred_username', 'profile', 'picture', 'website', 'gender',
  'birthdate', 'zoneinfo', 'locale', 'updated_at',
  'email', 'email_verified', 'phone_number', 'phone_number_verified',
  'address', 'nonce', 'auth_time', 'acr', 'amr', 'sid', 'at_hash', 'c_hash',
  'client_id', 'scope', 'scp', 'token_type',
])

// Source options shared by both editors.
export const BASE_SOURCES: ClaimSourceOption[] = [
  { id: 'user_field', label: 'From user profile', description: 'Pull from the user\'s profile', icon: User },
  { id: 'rbac_roles', label: 'From user roles', description: 'The user\'s assigned roles', icon: KeyRound },
  { id: 'rbac_permissions', label: 'From user permissions', description: 'Permissions from roles', icon: Lock },
  { id: 'static', label: 'Fixed value', description: 'Always the same value', icon: Database },
]

export const API_KEY_FIELD_SOURCE: ClaimSourceOption = {
  id: 'api_key_field',
  label: 'From API key',
  description: 'Read from this API key record',
  icon: Shield,
}

// Target options.
export const TARGET_OPTIONS: { id: ClaimTarget; label: string; description: string }[] = [
  { id: 'access_token', label: 'Access Token', description: 'Main token for API calls' },
  { id: 'id_token', label: 'ID Token', description: 'Tells the app who the user is' },
  { id: 'userinfo', label: 'UserInfo', description: 'Profile data endpoint' },
]

// User profile fields actually managed by AuthGlow (editable via the
// admin API) — do not list model attributes without a write path.
export const AVAILABLE_USER_FIELDS: ClaimFieldOption[] = [
  { value: 'email', label: 'email', desc: 'User email' },
  { value: 'first_name', label: 'first_name', desc: 'First name' },
  { value: 'last_name', label: 'last_name', desc: 'Last name' },
  { value: 'phone', label: 'phone', desc: 'Phone number' },
  { value: 'avatar_url', label: 'avatar_url', desc: 'Avatar image URL' },
]

// Available API key fields.
export const AVAILABLE_API_KEY_FIELDS: ClaimFieldOption[] = [
  { value: 'name', label: 'name', desc: 'The display name set at creation' },
  { value: 'key_prefix', label: 'key_prefix', desc: 'The public prefix (e.g. ak_ABCDEFGHIJ)' },
  { value: 'scopes', label: 'scopes', desc: 'The OAuth scopes the key was granted' },
  { value: 'tier', label: 'tier', desc: 'Free-form tier label (production, staging, …)' },
  { value: 'allowed_ips', label: 'allowed_ips', desc: 'The IP allowlist bound to the key' },
]

export const USER_FIELD_PICKER: ClaimSourceConfigPicker = {
  source: 'user_field',
  configKey: 'user_field',
  label: 'Which profile field?',
  emptyLabel: '— Select a field —',
  options: AVAILABLE_USER_FIELDS,
  errorMessage: 'Pick which user profile field to use.',
}

export const API_KEY_FIELD_PICKER: ClaimSourceConfigPicker = {
  source: 'api_key_field',
  configKey: 'api_key_field',
  label: 'Which API key attribute?',
  emptyLabel: '— Select an attribute —',
  options: AVAILABLE_API_KEY_FIELDS,
  errorMessage: 'Pick which API key attribute to use.',
}
