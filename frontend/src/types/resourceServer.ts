export type ResourceServerKind = 'mcp_server' | 'api'
export type ClientAccessPolicy = 'restricted' | 'any_client' | 'disabled'
export type GrantStatus = 'active' | 'revoked'

export interface ResourceServerScope {
  name: string
  display_name?: string | null
  description: string
}

export interface ResourceServer {
  resource_server_id: string
  name: string
  description?: string | null
  resource_uri: string
  kind: ResourceServerKind
  client_access_policy: ClientAccessPolicy
  allowed_scopes: ResourceServerScope[]
  introspection_client_id?: string | null
  logo_uri?: string | null
  documentation_uri?: string | null
  policy_uri?: string | null
  tos_uri?: string | null
  access_token_lifetime?: number | null
  is_active: boolean
  created_at: string
  updated_at: string
  created_by?: string | null
  updated_by?: string | null
}

export interface ResourceServerCreatePayload {
  name: string
  description?: string | null
  resource_uri?: string
  kind: ResourceServerKind
  client_access_policy: ClientAccessPolicy
  allowed_scopes: ResourceServerScope[]
  introspection_client_id?: string | null
  logo_uri?: string | null
  documentation_uri?: string | null
  policy_uri?: string | null
  tos_uri?: string | null
  access_token_lifetime?: number | null
}

export interface ResourceServerClientGrantCreatePayload {
  client_id: string
  scopes: string[]
  allow_user_delegation: boolean
  allow_client_credentials: boolean
}

export interface ResourceServerClientGrant {
  grant_id: string
  resource_server_id: string
  client_id: string
  scopes: string[]
  allow_user_delegation: boolean
  allow_client_credentials: boolean
  status: GrantStatus
  revoked_at?: string | null
  revoked_by?: string | null
  revoked_reason?: string | null
  created_at: string
  updated_at: string
  created_by?: string | null
}

export interface IntrospectionClientCandidate {
  client_id: string
  client_name: string
}

export interface ResourceServerIntrospectionClientLinkPayload {
  client_id?: string
  create_dedicated?: boolean
  client_name?: string
}

export interface ResourceServerIntrospectionClientResponse {
  resource_server_id: string
  introspection_client_id: string
  client_id: string
  client_name: string
  client_secret?: string | null
}
