export interface ApiKeyData {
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

export interface CreateForm {
  user_email: string
  name: string
  description: string
  scopes: string
  expires_in_days: string
  allowed_ips: string
  tier: string
}

export interface EditForm {
  name: string
  description: string
  scopes: string
  allowed_ips: string
  tier: string
  expires_in_days: string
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

export interface RotatedKey {
  api_key: string
  name: string
  key_id?: string
}

export const initialCreateForm: CreateForm = {
  user_email: '',
  name: '',
  description: '',
  scopes: '',
  expires_in_days: '',
  allowed_ips: '',
  tier: '',
}

export const initialEditForm: EditForm = {
  name: '',
  description: '',
  scopes: '',
  allowed_ips: '',
  tier: '',
  expires_in_days: '',
}
