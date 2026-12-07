import { useState } from 'react'
import { Plus, Trash2, Save, Shield } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { Loader } from '../../components/ui/Loader'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { notify } from '../../stores/toastStore'
import type { Permission } from './rbacTypes'

export function RbacPermissionsTab() {
  const [showCreate, setShowCreate] = useState(false)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [saving, setSaving] = useState(false)

  const { data: permissions, refetch, isLoading } = useApiQuery<Permission[]>(
    queryKeys.rbac.permissions,
    '/api/rbac/permissions',
  )
  const permList = Array.isArray(permissions) ? permissions : []

  const handleSave = async () => {
    setSaving(true)
    try {
      await api.post('/api/rbac/permissions', { name, description })
      setName('')
      setDescription('')
      setShowCreate(false)
      notify.success('Permission created.')
      await refetch()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to create permission')
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async () => {
    if (!deleteId) return
    try {
      await api.delete(`/api/rbac/permissions/${deleteId}`)
      setDeleteId(null)
      notify.success('Permission deleted.')
      await refetch()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to delete permission')
    }
  }

  return (
    <>
      <div className="mb-4">
        <Button icon={<Plus size={16} />} onClick={() => setShowCreate(true)}>
          Create Permission
        </Button>
      </div>

      {isLoading ? (
        <Loader size="md" className="py-8" />
      ) : permList.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-surface-2 bg-surface-1 py-16 text-center">
          <div className="rounded-2xl bg-surface-2 p-4">
            <Shield className="h-8 w-8 text-text-muted" />
          </div>
          <h3 className="mt-4 text-lg font-semibold text-text-primary">No permissions</h3>
          <p className="mt-2 max-w-sm text-sm text-text-muted">
            Create permissions to assign to roles.
          </p>
          <Button className="mt-6" icon={<Plus size={16} />} onClick={() => setShowCreate(true)}>
            Create Permission
          </Button>
        </div>
      ) : (
        <div className="rounded-2xl border border-surface-2 bg-surface-1 overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-surface-2">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Name</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase hidden md:table-cell">Description</th>
                <th className="px-6 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-2">
              {permList.map((p, i) => (
                <tr key={p.permission_id || p.name || i} className="hover:bg-surface-2/50">
                  <td className="px-6 py-3 text-sm font-medium text-text-primary">{p.name}</td>
                  <td className="px-6 py-3 text-sm text-text-secondary hidden md:table-cell">{p.description || '-'}</td>
                  <td className="px-6 py-3">
                    <IconButton
                      variant="danger"
                      onClick={() => setDeleteId(p.permission_id || p.name)}
                      className="hover:bg-transparent"
                      title="Delete permission"
                      aria-label="Delete permission"
                    >
                      <Trash2 size={14} />
                    </IconButton>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {showCreate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/50" onClick={() => setShowCreate(false)} />
          <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
            <h3 className="text-lg font-semibold text-text-primary">Create Permission</h3>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Name</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="users.read"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Description</label>
              <input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="View user profiles"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>
            <div className="flex gap-3 pt-2">
              <Button variant="secondary" className="flex-1" onClick={() => setShowCreate(false)}>Cancel</Button>
              <Button className="flex-1" onClick={handleSave} disabled={!name} loading={saving} icon={<Save size={16} />}>
                Create
              </Button>
            </div>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={!!deleteId}
        title="Delete Permission"
        message="This will remove the permission from all roles. This action cannot be undone."
        confirmLabel="Delete"
        variant="danger"
        onConfirm={handleDelete}
        onCancel={() => setDeleteId(null)}
      />
    </>
  )
}
