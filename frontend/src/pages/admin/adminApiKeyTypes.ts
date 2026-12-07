import type {
  AdminApiKeyData,
  ApiKeyCreateForm,
  ApiKeyEditForm,
  CreatedApiKey,
  RotatedApiKey,
} from '../../types/apiKey'

export type ApiKeyData = AdminApiKeyData
export type CreateForm = ApiKeyCreateForm
export type EditForm = ApiKeyEditForm
export type CreatedKey = CreatedApiKey
export type RotatedKey = RotatedApiKey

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
