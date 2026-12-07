/**
 * API key view models shared by the user page and the admin page.
 *
 * The user-facing and admin payloads differ on purpose: the admin list
 * carries the owning user and the tier, the user list carries usage data.
 */

export interface ApiKeyData {
  key_id: string
  name: string
  description: string | null
  scopes: string[]
  key_prefix: string
  is_active: boolean
  expires_at: string | null
  never_expires?: boolean
  last_used_at: string | null
  created_at: string
  allowed_ips: string[]
}

export interface AdminApiKeyData {
  key_id: string
  user_id: string
  user_email: string
  name: string
  description: string | null
  key_prefix: string
  scopes: string[]
  created_at: string
  is_active: boolean
  expires_at: string | null
  never_expires?: boolean
  allowed_ips: string[]
  tier?: string | null
}

/** Payload returned once on creation/rotation (plaintext shown one time). */
export interface CreatedApiKey {
  key_id: string
  api_key: string
  name: string
  key_prefix?: string
  requested_scopes: string[]
  granted_scopes: string[]
  filtered_scopes: string[]
}

export interface ApiKeyCreateForm {
  user_email: string
  name: string
  description: string
  scopes: string
  expires_in_days: string
  allowed_ips: string
  tier: string
}

export interface ApiKeyEditForm {
  name: string
  description: string
  scopes: string
  allowed_ips: string
  tier: string
  expires_in_days: string
}

export interface UserApiKeyEditForm {
  name: string
  description: string
  scopes: string
  allowed_ips: string
  expires_in_days: string
}

export interface RotatedApiKey {
  api_key: string
  name: string
  key_id?: string
}
