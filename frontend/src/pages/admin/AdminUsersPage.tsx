import { useState } from 'react'
import { Search, Loader2, ShieldOff, UserX, UserPlus, Mail, Save, LogOut } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { PageHeader } from '../../components/layout/PageHeader'
import { ScopePicker } from '../../components/shared/ScopePicker'
import { formatDateTime } from '../../lib/utils'
import { parseScopeInput } from '../../lib/scopes'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { notify } from '../../stores/toastStore'
import { UserDrawer } from './UserDrawer'
import type { AdminUser, RoleOption } from './userTypes'

/** Checkbox picker of RBAC roles (assign at create/invite time). */
function RolePicker(props: { value: string[]; onChange: (v: string[]) => void; testId?: string }) {
  const { value, onChange, testId } = props
  const { data } = useApiQuery<RoleOption[]>(['admin-roles-picker'], '/api/rbac/roles')
  const options = Array.isArray(data) ? data : []
  const toggle = (name: string) =>
    onChange(value.includes(name) ? value.filter((n) => n !== name) : [...value, name])
  return (
    <div className="flex flex-wrap gap-2" data-testid={testId}>
      {options.map((r) => (
        <label
          key={r.name}
          className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition-colors ${
            value.includes(r.name)
              ? 'border-brand-accent/50 bg-brand-wash text-brand-accent'
              : 'border-surface-2 bg-surface-1 text-text-secondary hover:border-brand-accent/40'
          }`}
        >
          <input
            type="checkbox"
            checked={value.includes(r.name)}
            onChange={() => toggle(r.name)}
            className="rounded border-surface-2 text-brand-accent focus:ring-brand-accent"
          />
          {r.name}
        </label>
      ))}
      {options.length === 0 && (
        <span className="text-[11px] text-text-muted">No roles defined yet — create them in Admin → RBAC.</span>
      )}
    </div>
  )
}

function UserAvatar({ first, last }: { first?: string; last?: string }) {
  const initials = ((first?.[0] ?? '') + (last?.[0] ?? '')).toUpperCase() || '?'
  return <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-brand-wash text-xs font-semibold text-brand-accent">{initials}</span>
}

export function AdminUsersPage() {
  useDocumentTitle('Admin Users')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [resetMfaId, setResetMfaId] = useState<string | null>(null)
  const [revokeSessionsId, setRevokeSessionsId] = useState<string | null>(null)
  const [showInvite, setShowInvite] = useState(false)
  const [inviteForm, setInviteForm] = useState({ email: '', first_name: '', last_name: '', scopes: '' })
  const [inviteRoles, setInviteRoles] = useState<string[]>([])
  const [inviting, setInviting] = useState(false)
  const [showCreate, setShowCreate] = useState(false)
  const [createForm, setCreateForm] = useState({ email: '', password: '', first_name: '', last_name: '', scopes: '', phone: '', avatar_url: '', email_verified: false })
  const [createRoles, setCreateRoles] = useState<string[]>([])
  const [creating, setCreating] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [bulkAction, setBulkAction] = useState<'activate' | 'deactivate' | 'delete' | null>(null)
  const [bulking, setBulking] = useState(false)
  const [detailUserId, setDetailUserId] = useState<string | null>(null)

  const [statusFilter, setStatusFilter] = useState<string>('all')
  const [mfaFilter, setMfaFilter] = useState<string>('all')
  const [verifiedFilter, setVerifiedFilter] = useState<string>('all')

  const limit = 15

  const queryParams = new URLSearchParams()
  queryParams.set('q', search)
  queryParams.set('limit', String(limit))
  queryParams.set('offset', String((page - 1) * limit))
  if (statusFilter !== 'all') queryParams.set('is_active', statusFilter === 'active' ? 'true' : 'false')
  if (mfaFilter !== 'all') queryParams.set('mfa_enabled', mfaFilter === 'enabled' ? 'true' : 'false')
  if (verifiedFilter !== 'all') queryParams.set('email_verified', verifiedFilter === 'verified' ? 'true' : 'false')

  const queryKey = ['admin-users', search, String(page), statusFilter, mfaFilter, verifiedFilter]
  const queryUrl = `/api/admin/users/search?${queryParams.toString()}`
  const { data, refetch, isLoading } = useApiQuery<{ items: AdminUser[]; total: number; limit: number; offset: number }>(
    queryKey, queryUrl, { enabled: true },
  )

  const users = data?.items ?? []
  const total = data?.total ?? 0
  const totalPages = Math.ceil(total / limit)

  const handleDelete = async () => { if (!deleteId) return; try { await api.delete(`/api/admin/users/${deleteId}`); setDeleteId(null); notify.success('User deleted.'); await refetch() } catch (e) { notify.error(e instanceof Error ? e.message : 'Failed') } }
  const handleResetMfa = async () => { if (!resetMfaId) return; try { await api.post(`/api/admin/users/${resetMfaId}/reset-mfa`); setResetMfaId(null); notify.success('MFA reset.'); await refetch() } catch (e) { notify.error(e instanceof Error ? e.message : 'Failed') } }
  const handleRevokeSessions = async () => { if (!revokeSessionsId) return; try { await api.post(`/api/admin/users/${revokeSessionsId}/sessions/revoke-all`); setRevokeSessionsId(null); notify.success('All sessions revoked.'); await refetch() } catch (e) { notify.error(e instanceof Error ? e.message : 'Failed') } }

  const handleToggleActive = async (id: string, isActive: boolean, isBootstrap?: boolean) => {
    if (isActive && isBootstrap) { notify.error('The bootstrap admin cannot be deactivated.'); return }
    try { await api.put(`/api/admin/users/${id}`, { is_active: !isActive }); await refetch() } catch (e) { notify.error(e instanceof Error ? e.message : 'Failed') }
  }

  const handleInvite = async () => {
    if (!inviteForm.email) return
    const { tokens, invalid } = parseScopeInput(inviteForm.scopes)
    if (invalid.length > 0) {
      notify.error(`Invalid scope token(s): ${invalid.join(', ')} — scopes are space-separated (RFC 6749).`)
      return
    }
    setInviting(true)
    try {
      await api.post('/api/users/invite', { email: inviteForm.email, first_name: inviteForm.first_name, last_name: inviteForm.last_name, scopes: tokens, roles: inviteRoles })
      setShowInvite(false); setInviteForm({ email: '', first_name: '', last_name: '', scopes: '' }); setInviteRoles([]); notify.success('User invited.'); await refetch()
    } catch (e) { notify.error(e instanceof Error ? e.message : 'Failed') } finally { setInviting(false) }
  }

  const handleCreate = async () => {
    if (!createForm.email || !createForm.password) return
    const { tokens, invalid } = parseScopeInput(createForm.scopes)
    if (invalid.length > 0) {
      notify.error(`Invalid scope token(s): ${invalid.join(', ')} — scopes are space-separated (RFC 6749).`)
      return
    }
    setCreating(true)
    try {
      await api.post('/api/admin/users/create', {
        email: createForm.email,
        password: createForm.password,
        first_name: createForm.first_name || null,
        last_name: createForm.last_name || null,
        phone: createForm.phone || null,
        avatar_url: createForm.avatar_url || null,
        scopes: tokens,
        roles: createRoles,
        email_verified: createForm.email_verified,
      })
      setShowCreate(false); setCreateForm({ email: '', password: '', first_name: '', last_name: '', scopes: '', phone: '', avatar_url: '', email_verified: false }); setCreateRoles([]); notify.success('User created.'); await refetch()
    } catch (e) { notify.error(e instanceof Error ? e.message : 'Failed') } finally { setCreating(false) }
  }

  const toggleSelect = (id: string) => { if (users.find(u => u.id === id)?.is_bootstrap) return; const n = new Set(selected); if (n.has(id)) n.delete(id); else n.add(id); setSelected(n) }
  const toggleSelectAll = () => setSelected(selected.size === selectable.length ? new Set() : new Set(selectable.map(u => u.id)))
  const selectable = users.filter(u => !u.is_bootstrap)

  const handleBulkAction = async () => {
    if (selected.size === 0 || !bulkAction) return; setBulking(true)
    try {
      const ids = Array.from(selected)
      if (bulkAction === 'delete') { for (const id of ids) await api.delete(`/api/admin/users/${id}`) }
      else await api.post('/api/admin/users/bulk', { user_ids: ids, action: bulkAction === 'activate' ? 'activate' : 'deactivate' })
      setSelected(new Set()); setBulkAction(null)
      notify.success(`${bulkAction === 'delete' ? 'Deleted' : bulkAction === 'activate' ? 'Activated' : 'Deactivated'} ${ids.length} user${ids.length !== 1 ? 's' : ''}.`)
      await refetch()
    } catch (e) { notify.error(e instanceof Error ? e.message : 'Bulk action failed') } finally { setBulking(false) }
  }

  const handleFilterChange = (setter: (v: string) => void) => (val: string) => { setter(val); setPage(1) }

  return (
    <div>
      <PageHeader title="Users" description="Manage registered users."
        actions={<div className="flex gap-2"><button onClick={() => setShowCreate(true)} data-testid="create-user-btn" className="flex items-center gap-2 rounded-xl border border-surface-2 bg-surface-1 px-4 py-2 text-sm font-semibold text-text-primary shadow-sm transition-all hover:scale-[1.02] active:scale-[0.98]"><UserPlus size={16} />Create User</button><button onClick={() => setShowInvite(true)} className="flex items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02] active:scale-[0.98]"><Mail size={16} />Invite User</button></div>}
      />

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="relative max-w-sm flex-1">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-text-muted" />
          <input value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} placeholder="Search by email or name..." data-testid="user-search-input" className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 pl-10 pr-4 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
        </div>
        <select value={statusFilter} onChange={e => handleFilterChange(setStatusFilter)(e.target.value)} data-testid="filter-status" className="rounded-xl border border-surface-2 bg-surface-1 px-3 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none">
          <option value="all">All Status</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
        </select>
        <select value={mfaFilter} onChange={e => handleFilterChange(setMfaFilter)(e.target.value)} data-testid="filter-mfa" className="rounded-xl border border-surface-2 bg-surface-1 px-3 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none">
          <option value="all">All MFA</option>
          <option value="enabled">MFA Enabled</option>
          <option value="disabled">MFA Disabled</option>
        </select>
        <select value={verifiedFilter} onChange={e => handleFilterChange(setVerifiedFilter)(e.target.value)} data-testid="filter-verified" className="rounded-xl border border-surface-2 bg-surface-1 px-3 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none">
          <option value="all">All Verified</option>
          <option value="verified">Email Verified</option>
          <option value="unverified">Email Unverified</option>
        </select>
      </div>

      {isLoading ? <div className="py-8 text-center"><Loader2 className="mx-auto h-6 w-6 animate-spin text-brand-accent" /></div>
      : users.length === 0 ? <div className="flex flex-col items-center justify-center py-16 text-center"><div className="rounded-2xl bg-surface-2 p-4"><Mail className="h-8 w-8 text-text-muted" /></div><h3 className="mt-4 text-lg font-semibold text-text-primary">No users found</h3><p className="mt-2 max-w-sm text-sm text-text-muted">{search || statusFilter !== 'all' || mfaFilter !== 'all' || verifiedFilter !== 'all' ? 'No matches. Try different filters.' : 'Get started by inviting your first user.'}</p>{!search && statusFilter === 'all' && mfaFilter === 'all' && verifiedFilter === 'all' && <button onClick={() => setShowInvite(true)} className="mt-6 inline-flex items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent hover:scale-[1.02]"><UserPlus size={16} />Invite User</button>}</div>
      : <>
        {selected.size > 0 && <div className="mb-3 flex items-center gap-3 rounded-xl bg-brand-wash border border-brand-accent/20 px-4 py-3" data-testid="bulk-action-bar"><span className="text-sm text-brand-accent font-medium">{selected.size} selected</span><div className="flex gap-2 ml-auto"><button onClick={() => setBulkAction('activate')} disabled={bulking} className="rounded-lg bg-semantic-success/10 px-3 py-1 text-xs font-medium text-semantic-success hover:bg-semantic-success/20 btn-cta">Activate</button><button onClick={() => setBulkAction('deactivate')} disabled={bulking} data-testid="bulk-deactivate-btn" className="rounded-lg bg-semantic-warning/10 px-3 py-1 text-xs font-medium text-semantic-warning hover:bg-semantic-warning/20 btn-cta">Deactivate</button><button onClick={() => setBulkAction('delete')} disabled={bulking} className="rounded-lg bg-semantic-error/10 px-3 py-1 text-xs font-medium text-semantic-error hover:bg-semantic-error/20 btn-cta">Delete</button><button onClick={() => { setSelected(new Set()); setBulkAction(null) }} className="rounded-lg bg-surface-2 px-3 py-1 text-xs text-text-secondary hover:bg-surface-3">Clear</button></div></div>}

        <div className="rounded-2xl border border-surface-2 bg-surface-1 overflow-x-auto">
          <table className="w-full"><thead className="border-b border-surface-2"><tr>
            <th className="px-4 py-3 w-10"><button onClick={toggleSelectAll} data-testid="bulk-select-all" className="rounded p-0.5 text-text-muted hover:text-text-primary">{selected.size === users.length && users.length > 0 ? '✓' : '☐'}</button></th>
            <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">User</th>
            <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Email</th>
            <th className="hidden md:table-cell px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">MFA</th>
            <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Active</th>
            <th className="hidden md:table-cell px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Logins</th>
            <th className="hidden md:table-cell px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Created</th>
            <th className="hidden md:table-cell px-4 py-2.5" />
          </tr></thead>
          <tbody className="divide-y divide-surface-2">
            {users.map(u => <tr key={u.id} className={`hover:bg-surface-2/50 cursor-pointer ${selected.has(u.id) ? 'bg-brand-wash-faint' : ''}`} onClick={() => setDetailUserId(u.id)} data-testid="user-table-row">
              <td className="px-4 py-3" onClick={e => e.stopPropagation()}><button onClick={() => toggleSelect(u.id)} disabled={u.is_bootstrap} title={u.is_bootstrap ? 'The bootstrap admin cannot be bulk-operated' : undefined} data-testid="user-select-checkbox" className="rounded p-0.5 text-text-muted hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-30">{selected.has(u.id) ? '✓' : '☐'}</button></td>
              <td className="px-4 py-2.5"><div className="flex items-center gap-3"><UserAvatar first={u.first_name} last={u.last_name} /><span className="text-sm font-medium text-text-primary">{u.first_name} {u.last_name}</span></div></td>
              <td className="px-4 py-2.5 text-sm text-text-secondary">{u.email}</td>
              <td className="hidden md:table-cell px-4 py-2.5"><span className={`inline-flex rounded-lg px-2 py-0.5 text-xs font-medium ${u.mfa_enabled ? 'bg-semantic-success/10 text-semantic-success' : 'bg-surface-2 text-text-muted'}`}>{u.mfa_enabled ? 'Enabled' : 'Disabled'}</span></td>
              <td className="px-4 py-2.5" onClick={e => e.stopPropagation()}><button onClick={() => handleToggleActive(u.id, u.is_active, u.is_bootstrap)} disabled={u.is_bootstrap} data-testid="toggle-active-btn" className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 min-h-[44px] py-1 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-40 ${u.is_active ? 'bg-semantic-success/10 text-semantic-success' : 'bg-semantic-error/10 text-semantic-error'}`}><span className={`h-1.5 w-1.5 rounded-full ${u.is_active ? 'bg-semantic-success' : 'bg-semantic-error'}`} />{u.is_active ? 'Active' : 'Inactive'}</button></td>
              <td className="hidden md:table-cell px-4 py-2.5 text-sm text-text-muted">{u.login_count ?? 0}</td>
              <td className="hidden md:table-cell px-4 py-2.5 text-sm text-text-muted">{formatDateTime(u.created_at)}</td>
              <td className="hidden md:table-cell px-4 py-2.5" onClick={e => e.stopPropagation()}><div className="flex gap-2"><button onClick={() => setRevokeSessionsId(u.id)} className="text-text-muted hover:text-semantic-warning" title="Revoke sessions"><LogOut size={14} /></button>{!u.is_federated && <button onClick={() => setResetMfaId(u.id)} className="text-text-muted hover:text-text-secondary" title="Reset MFA"><ShieldOff size={14} /></button>}{!u.is_federated && !u.is_bootstrap && <button onClick={() => setDeleteId(u.id)} className="text-text-muted hover:text-semantic-error" title="Delete"><UserX size={14} /></button>}</div></td>
            </tr>)}
          </tbody></table>
        </div>

        {totalPages > 1 && <div className="mt-4 flex items-center justify-between"><span className="text-xs text-text-muted">{total} user{total !== 1 ? 's' : ''} total</span><div className="flex gap-2">{Array.from({ length: totalPages }, (_, i) => <button key={i} onClick={() => setPage(i + 1)} className={`rounded-lg px-3 py-1 text-sm ${page === i + 1 ? 'bg-brand-accent text-white' : 'bg-surface-2 text-text-secondary hover:bg-surface-3'}`}>{i + 1}</button>)}</div></div>}
      </>}

      <ConfirmDialog open={!!deleteId} title="Delete User" message="This action cannot be undone." confirmLabel="Delete" variant="danger" onConfirm={handleDelete} onCancel={() => setDeleteId(null)} />
      <ConfirmDialog open={!!resetMfaId} title="Reset MFA" message="This will disable MFA for this user." confirmLabel="Reset MFA" variant="danger" onConfirm={handleResetMfa} onCancel={() => setResetMfaId(null)} />
      <ConfirmDialog open={!!revokeSessionsId} title="Revoke All Sessions" message="This will log out the user from all devices immediately." confirmLabel="Revoke All" variant="danger" onConfirm={handleRevokeSessions} onCancel={() => setRevokeSessionsId(null)} />
      <ConfirmDialog open={!!bulkAction} title={`${bulkAction} ${selected.size} Users`} message={`${bulkAction === 'delete' ? 'Permanently delete' : bulkAction === 'activate' ? 'Activate' : 'Deactivate'} ${selected.size} selected user${selected.size !== 1 ? 's' : ''}.`} confirmLabel="Confirm" variant="danger" onConfirm={handleBulkAction} onCancel={() => setBulkAction(null)} />

      {showCreate && <div className="fixed inset-0 z-50 flex items-center justify-center"><div className="absolute inset-0 bg-black/50" onClick={() => setShowCreate(false)} /><div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
        <h3 className="text-lg font-semibold text-text-primary">Create User</h3>
        <div><label className="mb-1 block text-xs font-medium text-text-muted">Email</label><input value={createForm.email} onChange={e => setCreateForm({...createForm, email: e.target.value})} placeholder="user@example.com" type="email" data-testid="create-user-email" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" /></div>
        <div><label className="mb-1 block text-xs font-medium text-text-muted">Password</label><input value={createForm.password} onChange={e => setCreateForm({...createForm, password: e.target.value})} placeholder="Minimum 8 characters" type="password" data-testid="create-user-password" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" /></div>
        <div className="grid grid-cols-2 gap-3"><div><label className="mb-1 block text-xs font-medium text-text-muted">First name</label><input value={createForm.first_name} onChange={e => setCreateForm({...createForm, first_name: e.target.value})} placeholder="First name" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" /></div><div><label className="mb-1 block text-xs font-medium text-text-muted">Last name</label><input value={createForm.last_name} onChange={e => setCreateForm({...createForm, last_name: e.target.value})} placeholder="Last name" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" /></div></div>
        <div className="grid grid-cols-2 gap-3"><div><label className="mb-1 block text-xs font-medium text-text-muted">Phone</label><input value={createForm.phone} onChange={e => setCreateForm({...createForm, phone: e.target.value})} placeholder="+1234567890" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" /></div><div><label className="mb-1 block text-xs font-medium text-text-muted">Avatar URL</label><input value={createForm.avatar_url} onChange={e => setCreateForm({...createForm, avatar_url: e.target.value})} placeholder="https://..." className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" /></div></div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Scopes</label>
          <ScopePicker
            value={createForm.scopes}
            onChange={(value) => setCreateForm({...createForm, scopes: value})}
            placeholder="Add custom scope"
            testId="create-user-scopes"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Roles</label>
          <RolePicker value={createRoles} onChange={setCreateRoles} testId="create-user-roles" />
          <p className="mt-1 text-[11px] text-text-muted">Admin authority = the &quot;Authglow Administrator&quot; role.</p>
        </div>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={createForm.email_verified} onChange={e => setCreateForm({...createForm, email_verified: e.target.checked})} data-testid="create-user-email-verified" className="rounded border-surface-2 text-brand-accent focus:ring-brand-accent" /><span className="text-text-primary">Email verified</span></label>
        <div className="flex gap-3 pt-2"><button onClick={() => setShowCreate(false)} className="flex-1 rounded-xl border border-surface-2 px-4 py-2 text-sm text-text-secondary hover:bg-surface-2">Cancel</button><button onClick={handleCreate} disabled={creating || !createForm.email || !createForm.password} data-testid="create-user-submit" className="btn-cta flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent">{creating ? <Loader2 size={16} className="animate-spin" /> : <UserPlus size={16} />}Create User</button></div>
      </div></div>}

      {showInvite && <div className="fixed inset-0 z-50 flex items-center justify-center"><div className="absolute inset-0 bg-black/50" onClick={() => setShowInvite(false)} /><div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
        <h3 className="text-lg font-semibold text-text-primary">Invite User</h3>
        <div><label className="mb-1 block text-xs font-medium text-text-muted">Email</label><input value={inviteForm.email} onChange={e => setInviteForm({...inviteForm, email: e.target.value})} placeholder="user@example.com" type="email" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" /></div>
        <div className="grid grid-cols-2 gap-3"><div><label className="mb-1 block text-xs font-medium text-text-muted">First name</label><input value={inviteForm.first_name} onChange={e => setInviteForm({...inviteForm, first_name: e.target.value})} placeholder="First name" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" /></div><div><label className="mb-1 block text-xs font-medium text-text-muted">Last name</label><input value={inviteForm.last_name} onChange={e => setInviteForm({...inviteForm, last_name: e.target.value})} placeholder="Last name" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" /></div></div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Initial scopes</label>
          <ScopePicker
            value={inviteForm.scopes}
            onChange={(value) => setInviteForm({...inviteForm, scopes: value})}
            placeholder="Add custom scope"
            testId="invite-user-scopes"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Roles</label>
          <RolePicker value={inviteRoles} onChange={setInviteRoles} testId="invite-user-roles" />
          <p className="mt-1 text-[11px] text-text-muted">Admin authority = the &quot;Authglow Administrator&quot; role.</p>
        </div>
        <div className="flex gap-3 pt-2"><button onClick={() => setShowInvite(false)} className="flex-1 rounded-xl border border-surface-2 px-4 py-2 text-sm text-text-secondary hover:bg-surface-2">Cancel</button><button onClick={handleInvite} disabled={inviting || !inviteForm.email} className="btn-cta flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent">{inviting ? <Loader2 size={16} className="animate-spin" /> : <Save size={16} />}Create User</button></div>
      </div></div>}

      {detailUserId && <UserDrawer userId={detailUserId} onClose={() => setDetailUserId(null)} onUserUpdated={refetch} />}
    </div>
  )
}
