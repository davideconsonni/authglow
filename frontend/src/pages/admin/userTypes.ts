// Shared view models for the admin users page and its detail drawer.

export interface RoleOption {
  role_id?: string
  id?: string
  name: string
  is_system: boolean
}

export interface UserRoleAssignmentRow {
  assignment_id: string
  user_id: string
  role_id: string
  role_name?: string | null
}

export interface AdminUser {
  id: string
  email: string
  first_name: string
  last_name: string
  is_active: boolean
  mfa_enabled: boolean
  created_at: string
  login_count: number
  is_federated: boolean
  is_bootstrap: boolean
}

export interface AdminUserDetail {
  id: string
  email: string
  first_name: string | null
  last_name: string | null
  is_active: boolean
  mfa_enabled: boolean
  email_verified: boolean
  login_count: number
  created_at: string
  updated_at: string
  last_login: string | null
  is_invited: boolean
  mfa_verified: boolean
  scopes: string[]
  failed_login_count: number
  password_expired: boolean
  locked_until: string | null
  suspended_until: string | null
  phone: string | null
  avatar_url: string | null
  is_federated: boolean
  is_bootstrap: boolean
}
