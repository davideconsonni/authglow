import { useState } from 'react'
import { Plus, X } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { IconButton } from '../../components/ui/IconButton'
import { notify } from '../../stores/toastStore'
import type { RoleOption, UserRoleAssignmentRow } from '../../types/user'

/** Roles management block inside the UserDrawer profile tab. */
export function UserRolesSection({ userId, onUserUpdated }: { userId: string; onUserUpdated: () => void }) {
  const { data: assignmentsRaw, refetch } = useApiQuery<UserRoleAssignmentRow[]>(
    queryKeys.rbac.userRolesDrawer(userId),
    `/api/rbac/user-roles/${userId}`,
  )
  const { data: rolesRaw } = useApiQuery<RoleOption[]>(queryKeys.users.rolesPicker, '/api/rbac/roles')
  const assigned = Array.isArray(assignmentsRaw) ? assignmentsRaw : []
  const allRoles = Array.isArray(rolesRaw) ? rolesRaw : []
  const unassigned = allRoles.filter((r) => !assigned.some((a) => a.role_id === (r.role_id ?? r.id)))
  const [selected, setSelected] = useState('')
  const [busy, setBusy] = useState(false)

  const assign = async () => {
    const role = unassigned.find((r) => (r.role_id ?? r.id) === selected)
    if (!role) return
    setBusy(true)
    try {
      await api.post('/api/rbac/user-roles', { user_id: userId, role_id: selected })
      notify.success(`Role "${role.name}" assigned.`)
      setSelected('')
      await refetch()
      onUserUpdated()
    } catch (err) {
      notify.error(err instanceof Error ? err.message : 'Failed to assign role')
    } finally {
      setBusy(false)
    }
  }

  const remove = async (roleId: string) => {
    setBusy(true)
    try {
      await api.delete(`/api/rbac/user-roles/${userId}/${roleId}`)
      notify.success('Role removed.')
      await refetch()
      onUserUpdated()
    } catch (err) {
      notify.error(err instanceof Error ? err.message : 'Failed to remove role')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-xl border border-surface-2 bg-surface-1 p-4 space-y-3" data-testid="user-roles-section">
      <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider">Roles</h3>
      <div className="flex flex-wrap gap-1.5 min-h-[28px]">
        {assigned.map((a) => (
          <span key={a.assignment_id} className="inline-flex items-center gap-1 rounded-lg bg-brand-wash px-2 py-0.5 text-[11px] font-medium text-brand-accent">
            {a.role_name ?? a.role_id}
            <IconButton
              variant="ghost"
              size="sm"
              onClick={() => remove(a.role_id)}
              disabled={busy}
              aria-label={`Remove role ${a.role_name ?? a.role_id}`}
              data-testid={`remove-role-${a.role_name ?? a.role_id}`}
              className="h-4 w-4 text-brand-accent/70 hover:bg-transparent hover:text-semantic-error"
            >
              <X size={12} />
            </IconButton>
          </span>
        ))}
        {assigned.length === 0 && <span className="text-[11px] text-text-muted italic">No roles assigned</span>}
      </div>
      {unassigned.length > 0 && (
        <div className="flex gap-2">
          <select
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
            data-testid="assign-role-select"
            className="flex-1 rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary focus:border-brand-accent focus:outline-none"
          >
            <option value="">Assign a role…</option>
            {unassigned.map((r) => (
              <option key={r.role_id ?? r.id} value={r.role_id ?? r.id}>{r.name}</option>
            ))}
          </select>
          <IconButton
            variant="ghost"
            size="sm"
            onClick={assign}
            disabled={busy || !selected}
            aria-label="Assign role"
            data-testid="assign-role-btn"
            className="bg-brand-wash px-2.5 text-brand-accent hover:bg-brand-wash-faint hover:text-brand-accent"
          >
            <Plus size={14} />
          </IconButton>
        </div>
      )}
      <p className="text-[11px] text-text-muted">
        Admin authority comes from the &quot;Authglow Administrator&quot; role — the last administrator cannot be removed
        (anti-lockout).
      </p>
    </div>
  )
}
