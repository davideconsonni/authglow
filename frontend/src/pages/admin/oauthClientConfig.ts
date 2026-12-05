// View models, constants and copy for the OAuth client admin form.

import { Cog, Globe, Monitor, Smartphone, Tv, type LucideIcon } from 'lucide-react'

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

export const ALL_GRANT_TYPES: { id: GrantType; label: string; desc: string }[] = [
  { id: 'authorization_code', label: 'Authorization Code', desc: 'User logs in via browser redirect' },
  { id: 'client_credentials', label: 'Client Credentials', desc: 'Machine-to-machine, no user' },
  { id: 'refresh_token', label: 'Refresh Token', desc: 'Issue long-lived refresh tokens' },
  {
    id: 'urn:ietf:params:oauth:grant-type:device_code',
    label: 'Device Code',
    desc: 'TV/CLI/IoT — RFC 8628 device flow',
  },
]

const SCOPE_DESCRIPTIONS: Record<string, string> = {
  openid: 'Verify your identity',
  profile: 'Access your profile information (name, picture)',
  email: 'Access your email address',
  phone: 'Access your phone number',
  address: 'Access your physical address',
  offline_access: 'Allow offline access (refresh tokens)',
  read: 'Read access to your data',
  write: 'Write access to your data',
}

export function getScopeLabel(scope: string): string {
  return SCOPE_DESCRIPTIONS[scope] || `Access to ${scope}`
}

export interface Template {
  id: string
  label: string
  desc: string
  icon: LucideIcon
  grant_types: GrantType[]
  is_confidential: boolean
  auth_method: AuthMethod
  require_pkce: boolean
  require_consent: boolean
  show_redirect_uris: boolean
  show_logout_uris: boolean
  access_token_lifetime: number
  refresh_token_lifetime: number
}

export const TEMPLATES: Template[] = [
  {
    id: 'web', label: 'Web App', desc: 'Traditional server-rendered app with backend', icon: Globe,
    grant_types: ['authorization_code', 'refresh_token'], is_confidential: true,
    auth_method: 'client_secret_basic', require_pkce: false, require_consent: true,
    show_redirect_uris: true, show_logout_uris: true, access_token_lifetime: 3600, refresh_token_lifetime: 2592000,
  },
  {
    id: 'spa', label: 'Single-Page App', desc: 'React/Vue/Svelte SPA — PKCE enforced', icon: Monitor,
    grant_types: ['authorization_code', 'refresh_token'], is_confidential: false,
    auth_method: 'none', require_pkce: true, require_consent: true,
    show_redirect_uris: true, show_logout_uris: true, access_token_lifetime: 3600, refresh_token_lifetime: 2592000,
  },
  {
    id: 'mobile', label: 'Mobile / Native', desc: 'iOS/Android app — PKCE + custom scheme redirect', icon: Smartphone,
    grant_types: ['authorization_code', 'refresh_token'], is_confidential: false,
    auth_method: 'none', require_pkce: true, require_consent: true,
    show_redirect_uris: true, show_logout_uris: true, access_token_lifetime: 3600, refresh_token_lifetime: 2592000,
  },
  {
    id: 'service', label: 'API / Service', desc: 'Machine-to-machine (client_credentials)', icon: Cog,
    grant_types: ['client_credentials', 'refresh_token'], is_confidential: true,
    auth_method: 'client_secret_basic', require_pkce: false, require_consent: false,
    show_redirect_uris: false, show_logout_uris: false, access_token_lifetime: 3600, refresh_token_lifetime: 2592000,
  },
  {
    id: 'device', label: 'Device Flow', desc: 'TV/CLI/IoT — no browser on device', icon: Tv,
    grant_types: ['urn:ietf:params:oauth:grant-type:device_code', 'refresh_token'], is_confidential: false,
    auth_method: 'none', require_pkce: false, require_consent: false,
    show_redirect_uris: false, show_logout_uris: false, access_token_lifetime: 3600, refresh_token_lifetime: 2592000,
  },
]

export function friendlyError(raw: string): string {
  if (raw.includes('client_name') && raw.includes('Field required')) return 'Application name is required.'
  if (raw.includes('redirect_uris') && raw.includes('List should have at least')) return 'Add at least one redirect URI.'
  if (raw.includes('grant_types') && raw.includes('List should have at least')) return 'Select at least one grant type.'
  return raw
}
