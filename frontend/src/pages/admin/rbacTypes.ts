/** Shared query key: roles are read from several RBAC sections. */
export const RBAC_ROLES_QUERY_KEY: string[] = ['admin-roles']

export interface Permission {
  permission_id?: string
  name: string
  description: string
}

export interface Role {
  id?: string
  role_id?: string
  name: string
  description: string
  permissions: string[]
  is_system: boolean
}

export interface UserRoleAssignment {
  role_id: string
  user_email?: string
  role_name?: string
  expires_at?: string | null
}
