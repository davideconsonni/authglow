/** Shared user/account view models used by the admin area and the drawer. */

export interface RoleOption {
  role_id?: string
  id?: string
  name: string
}

export interface UserRoleAssignmentRow {
  assignment_id: string
  role_id: string
  role_name?: string
  assigned_at?: string | null
  expires_at?: string | null
}

export interface AdminUser {
  id: string
  email: string
  first_name: string
  last_name: string
  email_verified: boolean
  is_active: boolean
  mfa_enabled: boolean
  login_count: number
  created_at: string
  is_bootstrap?: boolean
  is_federated?: boolean
  phone?: string | null
  avatar_url?: string | null
  scopes?: string[]
}

export interface AdminUserDetail extends AdminUser {
  failed_login_count: number
  last_login?: string | null
  locked_until?: string | null
  suspended_until?: string | null
  password_expired?: boolean
  updated_at?: string
}
