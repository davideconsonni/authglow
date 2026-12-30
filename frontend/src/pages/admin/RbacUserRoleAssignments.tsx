import { useState } from 'react'
import { Trash2, Shield } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { Loader } from '../../components/ui/Loader'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { formatDateTime } from '../../lib/utils'
import { notify } from '../../stores/toastStore'
import type { Role, UserRoleAssignment } from './rbacTypes'

/** A date-only expiration means the end of that day in UTC. */
function endOfDayUtc(date: string): string {
  return new Date(`${date}T23:59:59.999Z`).toISOString()
}

export function RbacUserRoleAssignments() {
  const [userEmail, setUserEmail] = useState('')
  const [selectedRole, setSelectedRole] = useState('')
  const [expiresAt, setExpiresAt] = useState('')
  const [assigning, setAssigning] = useState(false)
  const [revokeId, setRevokeId] = useState<string | null>(null)
  const [searchUserId, setSearchUserId] = useState('')
  const [searched, setSearched] = useState(false)

  const { data: allRoles } = useApiQuery<Role[]>(queryKeys.rbac.roles, '/api/rbac/roles')
  const roleOptions = Array.isArray(allRoles) ? allRoles : []

  // Fetch user roles only when searching for a specific user
  const { data: userRolesRaw, refetch, isLoading } = useApiQuery<UserRoleAssignment[]>(
    queryKeys.rbac.userRoles(searchUserId),
    `/api/rbac/user-roles/${searchUserId}`,
    { enabled: Boolean(searchUserId) },
  )
  const userRoles = Array.isArray(userRolesRaw) ? userRolesRaw : []

  const handleSearch = async () => {
    if (!userEmail.trim()) return
    try {
      const res = await api.get<{ items?: Array<{ id: string }> }>(`/api/admin/users/search?q=${encodeURIComponent(userEmail)}&limit=1`)
      const items = res?.items || (Array.isArray(res) ? res : [])
      if (items.length > 0) {
        setSearchUserId(items[0].id)
        setSearched(true)
      } else {
        notify.error('User not found')
      }
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to find user')
    }
  }

  const handleAssign = async () => {
    if (!searchUserId || !selectedRole) return
    setAssigning(true)
    try {
      const body: Record<string, unknown> = { user_id: searchUserId, role_id: selectedRole }
      if (expiresAt) body.expires_at = endOfDayUtc(expiresAt)
      await api.post('/api/rbac/user-roles', body)
      setSelectedRole(''); setExpiresAt('')
      notify.success('Role assigned.')
      await refetch()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to assign role')
    } finally { setAssigning(false) }
  }

  const handleRevoke = async () => {
    if (!revokeId) return
    try {
      await api.delete(`/api/rbac/user-roles/${searchUserId}/${revokeId}`)
      setRevokeId(null)
      notify.success('Assignment revoked.')
      await refetch()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to revoke')
    }
  }

  return (
    <div>
      <h2 className="mb-4 text-lg font-semibold text-text-primary">User Role Assignments</h2>
      <p className="mb-4 text-xs text-text-muted">Search for a user, see their assigned roles, and manage assignments.</p>

      <div className="mb-4 rounded-2xl border border-surface-2 bg-surface-1 p-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex-1 min-w-[200px]">
            <label htmlFor="rbac-user-email" className="mb-1 block text-xs font-medium text-text-muted">User email</label>
            <input
              id="rbac-user-email"
              value={userEmail}
              onChange={e => { setUserEmail(e.target.value); setSearchUserId(''); setSearched(false) }}
              placeholder="user@example.com"
              className="w-full rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent"
              onKeyDown={e => { if (e.key === 'Enter') handleSearch() }}
            />
          </div>
          <Button variant="ghost" className="bg-brand-wash text-brand-accent hover:bg-brand-wash-faint hover:text-brand-accent" onClick={handleSearch} disabled={!userEmail.trim()}>
            Search
          </Button>
        </div>
      </div>

      {searched && searchUserId && (
        <>
          <div className="mb-4 flex flex-wrap items-end gap-3 rounded-2xl border border-surface-2 bg-surface-1 p-4">
            <div className="flex-1 min-w-[180px]">
              <label htmlFor="rbac-assign-role" className="mb-1 block text-xs font-medium text-text-muted">Assign role</label>
              <select
                id="rbac-assign-role"
                value={selectedRole}
                onChange={e => setSelectedRole(e.target.value)}
                className="w-full rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm text-text-primary focus:border-brand-accent"
              >
                <option value="">Select a role...</option>
                {roleOptions.map(r => <option key={r.role_id || r.id} value={r.role_id || r.id}>{r.name || r.role_id || r.id}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="rbac-expires-at" className="mb-1 block text-xs font-medium text-text-muted">Expires (optional)</label>
              <input
                id="rbac-expires-at"
                type="date"
                value={expiresAt}
                onChange={e => setExpiresAt(e.target.value)}
                className="rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm text-text-primary focus:border-brand-accent"
              />
            </div>
            <Button
              onClick={handleAssign}
              disabled={!selectedRole}
              loading={assigning}
            >
              Assign
            </Button>
          </div>

          {isLoading ? (
            <Loader size="sm" className="py-4" />
          ) : userRoles.length === 0 ? (
            <div className="rounded-2xl border border-surface-2 bg-surface-1 p-8 text-center">
              <Shield className="mx-auto h-6 w-6 text-text-muted" />
              <p className="mt-2 text-sm text-text-muted">No roles assigned to this user.</p>
            </div>
          ) : (
            <div className="rounded-2xl border border-surface-2 bg-surface-1 overflow-x-auto">
              <table className="w-full">
                <thead className="border-b border-surface-2">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Email</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase hidden md:table-cell">Role</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase hidden md:table-cell">Expires</th>
                    <th className="px-6 py-3" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-surface-2">
                  {userRoles.map((ur, i: number) => (
                    <tr key={ur.role_id || i}>
                      <td className="px-6 py-3 text-sm text-text-primary">{ur.user_email || userEmail}</td>
                      <td className="px-6 py-3 text-sm text-text-secondary hidden md:table-cell">{ur.role_name || ur.role_id || '-'}</td>
                      <td className="px-6 py-3 text-sm text-text-muted hidden md:table-cell">{ur.expires_at ? formatDateTime(ur.expires_at) : 'Never'}</td>
                      <td className="px-6 py-3">
                        <IconButton variant="danger" onClick={() => setRevokeId(ur.role_id)} className="hover:bg-transparent" title="Revoke" aria-label="Revoke assignment"><Trash2 size={14} /></IconButton>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      <ConfirmDialog
        open={!!revokeId}
        title="Revoke Role Assignment"
        message="The user will lose all permissions granted by this role."
        confirmLabel="Revoke"
        variant="danger"
        onConfirm={handleRevoke}
        onCancel={() => setRevokeId(null)}
      />
    </div>
  )
}
