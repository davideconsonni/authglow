import { useState } from 'react'
import { Plus, Trash2, Save, Shield, Edit } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { Loader } from '../../components/ui/Loader'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { notify } from '../../stores/toastStore'
import type { Permission, Role } from './rbacTypes'

export function RbacRolesTab() {
  const [showCreate, setShowCreate] = useState(false)
  const [editId, setEditId] = useState<string | null>(null)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [selPerms, setSelPerms] = useState<string[]>([])
  const [saving, setSaving] = useState(false)

  const { data: roles, refetch: refetchRoles, isLoading } = useApiQuery<Role[]>(
    queryKeys.rbac.roles,
    '/api/rbac/roles',
  )
  const roleList = Array.isArray(roles) ? roles : []

  const { data: allPerms } = useApiQuery<Permission[]>(queryKeys.rbac.permissions, '/api/rbac/permissions')
  const permList = Array.isArray(allPerms) ? allPerms : []

  const resetForm = () => {
    setName('')
    setDescription('')
    setSelPerms([])
    setShowCreate(false)
    setEditId(null)
  }

  const openEdit = (r: Role) => {
    setEditId(r.role_id ?? r.id ?? null)
    setName(r.name)
    setDescription(r.description || '')
    setSelPerms(r.permissions)
    setShowCreate(true)
  }

  const handleSave = async () => {
    setSaving(true)
    try {
      if (editId) {
        await api.patch(`/api/rbac/roles/${editId}`, {
          name,
          description,
          permissions: selPerms,
        })
      } else {
        await api.post('/api/rbac/roles', {
          name,
          description,
          permissions: selPerms,
        })
      }
      resetForm()
      notify.success(editId ? 'Role updated.' : 'Role created.')
      await refetchRoles()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to save role')
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async () => {
    if (!deleteId) return
    try {
      await api.delete(`/api/rbac/roles/${deleteId}`)
      setDeleteId(null)
      notify.success('Role deleted.')
      await refetchRoles()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to delete role')
    }
  }

  const togglePerm = (permName: string) => {
    setSelPerms((p) => (p.includes(permName) ? p.filter((x) => x !== permName) : [...p, permName]))
  }

  return (
    <>
      <div className="mb-4">
        <Button icon={<Plus size={16} />} onClick={() => setShowCreate(true)}>
          Create Role
        </Button>
      </div>

      {isLoading ? (
        <Loader size="md" className="py-8" />
      ) : roleList.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-surface-2 bg-surface-1 py-16 text-center">
          <div className="rounded-2xl bg-surface-2 p-4">
            <Shield className="h-8 w-8 text-text-muted" />
          </div>
          <h3 className="mt-4 text-lg font-semibold text-text-primary">No roles</h3>
          <p className="mt-2 max-w-sm text-sm text-text-muted">
            Create roles and assign permissions to them.
          </p>
          <Button className="mt-6" icon={<Plus size={16} />} onClick={() => setShowCreate(true)}>
            Create Role
          </Button>
        </div>
      ) : (
        <div className="rounded-2xl border border-surface-2 bg-surface-1 overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-surface-2">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Name</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase hidden md:table-cell">Description</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase hidden md:table-cell">Permissions</th>
                <th className="px-6 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-2">
              {roleList.map((r, idx) => (
                <tr key={r.role_id || r.id || idx} className="hover:bg-surface-2/50">
                  <td className="px-6 py-3">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium text-text-primary">{r.name}</span>
                      {r.is_system && (
                        <span className="rounded-md bg-surface-2 px-1.5 py-0.5 text-[10px] font-medium text-text-muted">
                          SYSTEM
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-6 py-3 text-sm text-text-secondary hidden md:table-cell">{r.description || '-'}</td>
                  <td className="px-6 py-3 hidden md:table-cell">
                    <div className="flex flex-wrap gap-1">
                      {r.permissions?.length > 0 ? (
                        r.permissions.map((p, i) => (
                          <span
                            key={p || i}
                            className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary"
                          >
                            {p}
                          </span>
                        ))
                      ) : (
                        <span className="text-xs text-text-muted">None</span>
                      )}
                    </div>
                  </td>
                  <td className="px-6 py-3">
                    <div className="flex gap-2">
                      {!r.is_system && (
                        <>
                          <IconButton
                            variant="ghost"
                            onClick={() => openEdit(r)}
                            className="hover:bg-transparent hover:text-text-secondary"
                            title="Edit role"
                            aria-label="Edit role"
                          >
                            <Edit size={14} />
                          </IconButton>
                          <IconButton
                            variant="danger"
                            onClick={() => setDeleteId(r.role_id ?? r.id ?? null)}
                            className="hover:bg-transparent"
                            title="Delete role"
                            aria-label="Delete role"
                          >
                            <Trash2 size={14} />
                          </IconButton>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {showCreate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/50" onClick={resetForm} />
          <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent max-h-[90vh] overflow-y-auto">
            <h3 className="text-lg font-semibold text-text-primary">
              {editId ? 'Edit Role' : 'Create Role'}
            </h3>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Role name</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="admin"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Description</label>
              <input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Administrator role"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>
            <div>
              <p className="mb-2 text-xs font-medium text-text-muted">
                Permissions ({selPerms.length} selected)
              </p>
              <div className="max-h-48 overflow-y-auto space-y-1 rounded-xl border border-surface-2 bg-surface-1 p-2">
                {permList.map((p, i) => (
                  <label
                    key={p.permission_id || p.name || i}
                    className="flex items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-surface-2/50 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={selPerms.includes(p.name)}
                      onChange={() => togglePerm(p.name)}
                      className="accent-brand-accent"
                    />
                    <div className="flex flex-col">
                      <span className="text-xs text-text-primary">{p.name}</span>
                      {p.description && (
                        <span className="text-[10px] text-text-muted">{p.description}</span>
                      )}
                    </div>
                  </label>
                ))}
                {permList.length === 0 && (
                  <p className="p-2 text-xs text-text-muted">No permissions available</p>
                )}
              </div>
            </div>
            <div className="flex gap-3 pt-2">
              <Button variant="secondary" className="flex-1" onClick={resetForm}>Cancel</Button>
              <Button className="flex-1" onClick={handleSave} disabled={!name} loading={saving} icon={<Save size={16} />}>
                Save
              </Button>
            </div>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={!!deleteId}
        title="Delete Role"
        message="This will remove the role from all assigned users. This action cannot be undone."
        confirmLabel="Delete"
        variant="danger"
        onConfirm={handleDelete}
        onCancel={() => setDeleteId(null)}
      />
    </>
  )
}
