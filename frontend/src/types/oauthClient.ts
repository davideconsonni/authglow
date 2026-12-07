/** OAuth client view models shared by the admin list and the create/edit form. */

export interface OAuthClient {
  id?: string
  client_id: string
  client_name?: string
  name?: string
  is_confidential: boolean
  redirect_uris: string[]
  allowed_post_logout_redirect_uris?: string[]
  grant_types: string[]
  scopes?: string[]
  allowed_scopes?: string[]
  is_active: boolean
  require_pkce?: boolean
  require_consent?: boolean
  description?: string
  logo_uri?: string
  homepage_uri?: string
  terms_uri?: string
  privacy_uri?: string
  access_token_lifetime?: number
  refresh_token_lifetime?: number
  custom_css?: string | null
  branding?: Record<string, unknown> | null
  token_endpoint_auth_method?: string
  has_client_secret_jwt_key?: boolean
  public_jwk?: Record<string, unknown> | null
  dpop_bound?: boolean
}

export type GrantType =
  | 'authorization_code'
  | 'client_credentials'
  | 'refresh_token'
  | 'urn:ietf:params:oauth:grant-type:device_code'

// T.2: extended to cover the FAPI 2.0 / RFC 7521 alternatives.
export type AuthMethod =
  | 'client_secret_basic'
  | 'client_secret_post'
  | 'client_secret_jwt'
  | 'private_key_jwt'
  | 'none'
