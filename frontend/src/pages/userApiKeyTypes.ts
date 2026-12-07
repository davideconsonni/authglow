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

export interface CreatedKey {
  key_id: string
  api_key: string
  name: string
  key_prefix?: string
  requested_scopes: string[]
  granted_scopes: string[]
  filtered_scopes: string[]
}

export interface EditForm {
  name: string
  description: string
  scopes: string
  allowed_ips: string
  expires_in_days: string
}
