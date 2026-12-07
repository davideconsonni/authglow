// Per-row actions use the shared IconButton primitive with the house
// convention for icon + hover colour:
//
//   rotate  → RefreshCw 14px, hover text-brand-accent
//   edit    → Pencil    14px, hover text-text-secondary
//   disable → Ban       14px, hover text-semantic-warning
//   enable  → RotateCcw 14px, hover text-semantic-success
//   delete  → Trash2    14px, hover text-semantic-error
import { useState } from 'react'
import { Trash2, Key, Plus, Save, Ban, Copy, Check, RotateCcw, Pencil, X, RefreshCw } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery, useApiKeyInvalidation } from '../../hooks/useApi'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { RotateSecretDialog } from '../../components/admin/RotateSecretDialog'
import { Banner } from '../../components/shared/Banner'
import { ApiKeyClaimsTab } from '../../components/admin/ApiKeyClaimsTab'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { Loader } from '../../components/ui/Loader'
import { SearchInput } from '../../components/ui/SearchInput'
import { PageHeader } from '../../components/layout/PageHeader'
import { ScopePicker } from '../../components/shared/ScopePicker'
import { formatDateTime } from '../../lib/utils'
import { parseScopeInput } from '../../lib/scopes'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { notify } from '../../stores/toastStore'

interface ApiKeyData {
  key_id: string
  user_id: string
  user_email: string
  name: string
  description: string | null
  key_prefix: string
  scopes: string[]
  created_at: string
  is_active: boolean
  expires_at: string | null
  never_expires?: boolean
  allowed_ips: string[]
  tier?: string | null
}

interface CreateForm {
  user_email: string
  name: string
  description: string
  scopes: string
  expires_in_days: string
  allowed_ips: string
  tier: string
}

interface EditForm {
  name: string
  description: string
  scopes: string
  allowed_ips: string
  tier: string
  expires_in_days: string
}

interface CreatedKey {
  key_id: string
  api_key: string
  name: string
  key_prefix?: string
  requested_scopes: string[]
  granted_scopes: string[]
  filtered_scopes: string[]
}

const initialForm: CreateForm = {
  user_email: '',
  name: '',
  description: '',
  scopes: '',
  expires_in_days: '',
  allowed_ips: '',
  tier: '',
}

const initialEdit: EditForm = {
  name: '',
  description: '',
  scopes: '',
  allowed_ips: '',
  tier: '',
  expires_in_days: '',
}

export function AdminApiKeysPage() {
  useDocumentTitle('Admin API Keys')
  const [search, setSearch] = useState('')
  const [revokeId, setRevokeId] = useState<string | null>(null)
  const [restoreId, setRestoreId] = useState<string | null>(null)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  // For the safeword delete dialog we surface the key name to
  // the operator so they can confirm they are acting on the
  // right record.
  const [deleteName, setDeleteName] = useState<string>('')
  // Regenerate-secret flow: bounded to the same safeword dialog
  // shape as delete. The new plaintext is shown in a show-once
  // modal that mirrors ``createdKey``.
  const [rotateId, setRotateId] = useState<string | null>(null)
  const [rotateName, setRotateName] = useState<string>('')
  const [cleaning, setCleaning] = useState(false)
  const [showCreate, setShowCreate] = useState(false)
  const [form, setForm] = useState<CreateForm>(initialForm)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [createdKey, setCreatedKey] = useState<CreatedKey | null>(null)
  const [copied, setCopied] = useState(false)
  // Holds the freshly-rotated API key (plaintext only, shown once).
  const [rotatedKey, setRotatedKey] = useState<{
    api_key: string
    name: string
    key_id?: string
  } | null>(null)
  const [rotatedCopied, setRotatedCopied] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editForm, setEditForm] = useState<EditForm>(initialEdit)
  const [editNeverExpires, setEditNeverExpires] = useState(false)
  const [savingEdit, setSavingEdit] = useState(false)
  // Token Claims policy editor modal — opened from the per-row
  // KeyRound button. Tracks the key so the modal can call the
  // /api/admin/api-keys/{id}/claim-policy endpoint.
  const [claimsKey, setClaimsKey] = useState<{ id: string; name: string } | null>(null)

  const queryParam = search ? `?q=${encodeURIComponent(search)}` : ''
  const { data, refetch, isLoading } = useApiQuery<ApiKeyData[] | { items?: ApiKeyData[]; keys?: ApiKeyData[] }>(
    ['admin-keys', search],
    `/api/admin/keys${queryParam}`,
  )
  const { invalidateApiKeyLists } = useApiKeyInvalidation()
  const keys: ApiKeyData[] = Array.isArray(data) ? data : (data?.items || data?.keys || [])

  const handleRevoke = async () => {
    if (!revokeId) return
    try {
      await api.post(`/api/keys/${revokeId}/revoke`)
      setRevokeId(null)
      notify.success('Key revoked. You can restore it later if needed.')
      await refetch()
      invalidateApiKeyLists()
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to revoke key'
      notify.error(msg)
    }
  }

  const handleRestore = async () => {
    if (!restoreId) return
    try {
      await api.patch(`/api/keys/${restoreId}`, { is_active: true })
      setRestoreId(null)
      notify.success('Key restored successfully.')
      await refetch()
      invalidateApiKeyLists()
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to restore key'
      notify.error(msg)
    }
  }

  // The destructive delete is now handled by <RotateSecretDialog>
  // with safeword confirmation. The onSuccess callback closes the
  // dialog and refetches the list.

  const handleCleanup = async () => {
    setCleaning(true)
    try {
      await api.post('/api/admin/keys/cleanup')
      notify.success('Expired keys cleaned up.')
      await refetch()
      invalidateApiKeyLists()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to cleanup keys')
    } finally {
      setCleaning(false)
    }
  }

  const handleCreate = async () => {
    if (!form.name || !form.user_email) return
    setSaving(true)
    setFormError(null)
    try {
      const { tokens: parsedScopes, invalid } = parseScopeInput(form.scopes)
      if (invalid.length > 0) {
        setFormError(`Invalid scope token(s): ${invalid.join(', ')} — scopes are space-separated (RFC 6749).`)
        return
      }
      const allowed_ips = form.allowed_ips
        ? form.allowed_ips.split(',').map((s) => s.trim()).filter(Boolean)
        : []
      const body: Record<string, unknown> = {
        name: form.name,
        description: form.description.trim() || null,
        scopes: parsedScopes,
        user_email: form.user_email,
        allowed_ips,
        tier: form.tier.trim() || null,
      }
      const days = parseInt(form.expires_in_days, 10)
      if (!isNaN(days) && days > 0) {
        body.expires_in_days = days
      }
      const result = await api.post<CreatedKey>('/api/keys', body)
      setShowCreate(false)
      setForm(initialForm)
      setCreatedKey({
        key_id: result.key_id,
        api_key: result.api_key,
        name: result.name || form.name,
        key_prefix: result.key_prefix,
        requested_scopes: result.requested_scopes || [],
        granted_scopes: result.granted_scopes || [],
        filtered_scopes: result.filtered_scopes || [],
      })
      setCopied(false)
      await refetch()
      invalidateApiKeyLists()
    } catch (err: unknown) {
      setFormError(err instanceof Error ? err.message : 'Failed to create key')
    } finally {
      setSaving(false)
    }
  }

  const openEdit = (k: ApiKeyData) => {
    setEditingId(k.key_id)
    setEditForm({
      name: k.name,
      description: k.description || '',
      scopes: (k.scopes || []).join(' '),
      allowed_ips: (k.allowed_ips || []).join(', '),
      tier: k.tier || '',
      expires_in_days: '',
    })
    setEditNeverExpires(!!k.never_expires || k.expires_at === null)
  }

  const closeEdit = () => {
    setEditingId(null)
    setEditForm(initialEdit)
    setEditNeverExpires(false)
  }

  const handleSaveEdit = async () => {
    if (!editingId) return
    const { tokens: editScopes, invalid } = parseScopeInput(editForm.scopes)
    if (invalid.length > 0) {
      notify.error(`Invalid scope token(s): ${invalid.join(', ')} — scopes are space-separated (RFC 6749).`)
      return
    }
    setSavingEdit(true)
    try {
      await api.patch(`/api/keys/${editingId}`, {
        name: editForm.name,
        description: editForm.description.trim() || null,
        scopes: editScopes,
        allowed_ips: editForm.allowed_ips
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        tier: editForm.tier.trim() || null,
        ...(editNeverExpires
          ? { never_expires: true }
          : editForm.expires_in_days
            ? { expires_in_days: parseInt(editForm.expires_in_days, 10) }
            : {}),
      })
      closeEdit()
      notify.success('Key updated.')
      await refetch()
      invalidateApiKeyLists()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to update key')
    } finally {
      setSavingEdit(false)
    }
  }

  const handleCopyKey = () => {
    if (!createdKey) return
    navigator.clipboard.writeText(createdKey.api_key)
    setCopied(true)
    setTimeout(() => setCopied(false), 3000)
  }

  const closeCreatedKey = () => {
    setCreatedKey(null)
    setCopied(false)
  }

  return (
    <div>
      <PageHeader
        title="API Keys"
        description="Manage all API keys across users."
        actions={
          <div className="flex gap-2">
            <Button
              variant="secondary"
              size="sm"
              className="border-semantic-error/30 text-semantic-error hover:bg-semantic-error/10"
              onClick={handleCleanup}
              loading={cleaning}
            >
              Cleanup Expired
            </Button>
            <Button icon={<Plus size={16} />} onClick={() => setShowCreate(true)}>
              Create Key
            </Button>
          </div>
        }
      />

      <div className="mb-4">
        <SearchInput
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          onClear={() => setSearch('')}
          placeholder="Filter by user email..."
          containerClassName="max-w-sm"
        />
      </div>

      {isLoading ? (
        <Loader size="md" className="py-8" />
      ) : !keys || keys.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-surface-2 bg-surface-1 py-16 text-center">
          <div className="rounded-2xl bg-surface-2 p-4">
            <Key className="h-8 w-8 text-text-muted" />
          </div>
          <h3 className="mt-4 text-lg font-semibold text-text-primary">No API keys</h3>
          <p className="mt-2 max-w-sm text-sm text-text-muted">
            {search
              ? 'No keys match your filter. Try different keywords.'
              : 'Create your first API key to get started.'}
          </p>
          {!search && (
            <Button className="mt-6" icon={<Plus size={16} />} onClick={() => setShowCreate(true)}>
              Create Key
            </Button>
          )}
        </div>
      ) : (
        <div className="rounded-2xl border border-surface-2 bg-surface-1 overflow-x-auto">
          <table className="w-full">
              <thead className="border-b border-surface-2">
                <tr>
                  <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">User</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Name</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Prefix</th>
                  <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Scopes</th>
                  <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">IP Restriction</th>
                  <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Created</th>
                  <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Expires</th>
                  <th className="px-6 py-3" />
                </tr>
              </thead>
            <tbody className="divide-y divide-surface-2">
              {keys.map((k, i) => (
                <tr key={k.key_id || `key-${i}`} className={`hover:bg-surface-2/50 ${!k.is_active ? 'opacity-50' : ''}`}>
                  <td className="px-6 py-3 text-sm text-text-primary">{k.user_email}</td>
                  <td className="px-6 py-3 text-sm text-text-secondary">
                    <div>{k.name}</div>
                    {k.description && (
                      <p
                        className="mt-0.5 max-w-md truncate text-xs text-text-muted"
                        title={k.description}
                        data-testid="key-description-display"
                      >
                        {k.description}
                      </p>
                    )}
                  </td>
                  <td className="px-6 py-3">
                    <code className="text-xs font-mono text-text-secondary">{k.key_prefix}</code>
                  </td>
                  <td className="hidden md:table-cell px-6 py-3">
                    <div className="flex flex-wrap gap-1">
                      {k.scopes?.map((s, si) => (
                        <span
                          key={`${s}-${si}`}
                          className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary"
                        >
                          {s}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="hidden md:table-cell px-6 py-3" data-testid="key-ips-display">
                    {k.allowed_ips && k.allowed_ips.length > 0 ? (
                      <span
                        className="rounded-lg bg-brand-wash px-2 py-0.5 text-xs text-brand-accent"
                        title={k.allowed_ips.join(', ')}
                      >
                        {k.allowed_ips[0]}{k.allowed_ips.length > 1 ? ` +${k.allowed_ips.length - 1}` : ''}
                      </span>
                    ) : (
                      <span className="text-xs text-text-muted">—</span>
                    )}
                  </td>
                  <td className="hidden md:table-cell px-6 py-3 text-sm text-text-muted">{formatDateTime(k.created_at)}</td>
                  <td className="hidden md:table-cell px-6 py-3 text-sm text-text-muted">
                    {k.expires_at ? formatDateTime(k.expires_at) : 'Never'}
                  </td>
                  <td className="px-6 py-3">
                    <div className="flex gap-2">
                      <IconButton
                        variant="ghost"
                        onClick={() => openEdit(k)}
                        data-testid="key-edit-btn"
                        className="hover:bg-transparent hover:text-text-secondary"
                        title="Edit key"
                        aria-label="Edit key"
                      >
                        <Pencil size={14} />
                      </IconButton>
                      <IconButton
                        variant="ghost"
                        onClick={() => setClaimsKey({ id: k.key_id, name: k.name })}
                        data-testid="open-claims-btn"
                        className="hover:bg-transparent hover:text-brand-accent"
                        title="Token Claims (customize JWT claims)"
                        aria-label="Token claims"
                      >
                        <Key size={14} />
                      </IconButton>
                      {k.is_active ? (
                        <IconButton
                          variant="warning"
                          onClick={() => setRevokeId(k.key_id)}
                          className="hover:bg-transparent"
                          title="Deactivate key (reversible)"
                          aria-label="Deactivate key"
                        >
                          <Ban size={14} />
                        </IconButton>
                      ) : (
                        <IconButton
                          variant="ghost"
                          onClick={() => setRestoreId(k.key_id)}
                          className="hover:bg-transparent hover:text-semantic-success"
                          title="Reactivate key"
                          aria-label="Reactivate key"
                        >
                          <RotateCcw size={14} />
                        </IconButton>
                      )}
                      <IconButton
                        variant="ghost"
                        onClick={() => { setRotateId(k.key_id); setRotateName(k.name) }}
                        className="hover:bg-transparent hover:text-brand-accent"
                        title="Rotate secret (regenerates the credential)"
                        aria-label="Rotate secret"
                        data-testid="rotate-key-btn"
                      >
                        <RefreshCw size={14} />
                      </IconButton>
                      <IconButton
                        variant="danger"
                        onClick={() => { setDeleteId(k.key_id); setDeleteName(k.name) }}
                        className="hover:bg-transparent"
                        title="Delete key permanently (irreversible)"
                        aria-label="Delete key"
                      >
                        <Trash2 size={14} />
                      </IconButton>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmDialog
        open={!!revokeId}
        title="Deactivate API Key"
        message="The key will stop working immediately but you can reactivate it later. Use Delete if you want to remove it permanently."
        confirmLabel="Deactivate"
        variant="danger"
        onConfirm={handleRevoke}
        onCancel={() => setRevokeId(null)}
      />

      <ConfirmDialog
        open={!!restoreId}
        title="Reactivate API Key"
        message="This will make the key active again. All services using this key will regain access."
        confirmLabel="Reactivate"
        variant="danger"
        onConfirm={handleRestore}
        onCancel={() => setRestoreId(null)}
      />

      <RotateSecretDialog
        open={!!deleteId}
        targetId={deleteId}
        targetLabel={deleteName}
        purpose="api_key_delete"
        onClose={() => {
          setDeleteId(null)
          setDeleteName('')
        }}
        onSuccess={async () => {
          notify.success('Key deleted successfully.')
          await refetch()
          invalidateApiKeyLists()
        }}
        onError={(msg) => notify.error(msg)}
      />

      <RotateSecretDialog
        open={!!rotateId}
        targetId={rotateId}
        targetLabel={rotateName}
        purpose="api_key_rotate"
        onClose={() => {
          setRotateId(null)
          setRotateName('')
        }}
        onSuccess={(newCredential) => {
          if (newCredential) {
            setRotatedKey({ api_key: newCredential, name: rotateName })
            setRotatedCopied(false)
            notify.success('Secret rotated. Copy it now.')
          }
          void refetch()
          invalidateApiKeyLists()
        }}
        onError={(msg) => notify.error(msg)}
      />

      {showCreate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/50" onClick={() => { setShowCreate(false); setForm(initialForm); setFormError(null) }} />
          <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
            <h3 className="text-lg font-semibold text-text-primary">Create API Key</h3>

            {formError && (
              <Banner
                variant="error"
                size="sm"
                onDismiss={() => setFormError(null)}
                data-testid="apikey-form-error"
              >
                {formError}
              </Banner>
            )}

            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">User email</label>
              <input
                value={form.user_email}
                onChange={(e) => setForm({ ...form, user_email: e.target.value })}
                placeholder="user@example.com"
                type="email"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Key name</label>
              <input
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="Production API key"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Scopes</label>
              <ScopePicker
                value={form.scopes}
                onChange={(value) => setForm({ ...form, scopes: value })}
                placeholder="Add custom scope"
                testId="key-scopes"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Description (optional)</label>
              <textarea
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
                placeholder="e.g. Production server backup automation, rotated 2026-Q3"
                rows={2}
                data-testid="key-description-input"
                className="w-full resize-y rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Expiration (days, optional)</label>
              <input
                value={form.expires_in_days}
                onChange={(e) => setForm({ ...form, expires_in_days: e.target.value })}
                placeholder="365"
                type="number"
                min="1"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Restrict to IPs or CIDR ranges (comma-separated, optional)</label>
              <input
                value={form.allowed_ips}
                onChange={(e) => setForm({ ...form, allowed_ips: e.target.value })}
                placeholder="203.0.113.5, 198.51.100.0/24"
                data-testid="key-allowed-ips-input"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Tier (optional)</label>
              <input
                value={form.tier}
                onChange={(e) => setForm({ ...form, tier: e.target.value })}
                placeholder="production, staging, dev"
                data-testid="key-tier-input"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>

            <div className="flex gap-3 pt-2">
              <Button
                variant="secondary"
                className="flex-1"
                onClick={() => { setShowCreate(false); setForm(initialForm); setFormError(null) }}
              >
                Cancel
              </Button>
              <Button
                className="flex-1"
                onClick={handleCreate}
                disabled={!form.name || !form.user_email}
                loading={saving}
                icon={<Save size={16} />}
              >
                Create Key
              </Button>
            </div>
          </div>
        </div>
      )}

      {createdKey && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/50" onClick={closeCreatedKey} />
          <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
            <div className="text-center space-y-2">
              <div className="rounded-2xl bg-semantic-success/10 p-3 inline-block">
                <Key size={24} className="text-semantic-success" />
              </div>
              <h3 className="text-lg font-semibold text-text-primary">API Key Created</h3>
              <p className="text-xs text-semantic-warning">
                Copy this key now. You won't be able to see it again.
              </p>
            </div>

            <div className="rounded-xl border border-surface-2 bg-surface-2 p-3">
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs text-text-muted">{createdKey.name}</span>
                <span className="text-[10px] font-mono text-text-muted">{createdKey.key_id}</span>
              </div>
              <div className="flex items-center gap-2">
                <code className="flex-1 break-all text-sm font-mono text-text-primary">
                  {createdKey.api_key}
                </code>
                <IconButton
                  variant="ghost"
                  size="md"
                  onClick={handleCopyKey}
                  className="shrink-0 rounded-xl hover:bg-surface-3 hover:text-text-secondary"
                  title="Copy key"
                  aria-label="Copy key"
                >
                  {copied ? <Check size={16} className="text-semantic-success" /> : <Copy size={16} />}
                </IconButton>
              </div>
            </div>

            {createdKey.filtered_scopes && createdKey.filtered_scopes.length > 0 && (
              <div
                role="alert"
                data-testid="scope-filter-warning"
                className="rounded-xl border border-semantic-warning/30 bg-semantic-warning/10 p-3 text-left"
              >
                <p className="text-xs font-medium text-semantic-warning">Some scopes were filtered</p>
                <p className="mt-1 text-xs text-text-secondary">
                  Requested: <code className="font-mono">{createdKey.requested_scopes.join(', ') || '(none)'}</code>
                </p>
                <p className="text-xs text-text-secondary">
                  Granted: <code className="font-mono">{createdKey.granted_scopes.join(', ') || '(none)'}</code>
                </p>
                <p className="text-xs text-text-secondary">
                  Filtered: <code className="font-mono">{createdKey.filtered_scopes.join(', ')}</code>
                </p>
                <p className="mt-1 text-[11px] text-text-muted">
                  These scopes were not granted because they are not available on the calling admin&apos;s account.
                </p>
              </div>
            )}

            <Button
              className="w-full"
              onClick={closeCreatedKey}
            >
              Done
            </Button>
          </div>
        </div>
      )}

      {rotatedKey && (
        <div className="fixed inset-0 z-50 flex items-center justify-center" data-testid="rotated-key-modal">
          <div
            className="absolute inset-0 bg-black/50"
            onClick={() => { setRotatedKey(null); setRotatedCopied(false) }}
          />
          <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
            <div className="text-center space-y-2">
              <div className="rounded-2xl bg-semantic-success/10 p-3 inline-block">
                <Key size={24} className="text-semantic-success" />
              </div>
              <h3 className="text-lg font-semibold text-text-primary">API Key Secret Regenerated</h3>
              <p className="text-xs text-semantic-warning">
                Copy this secret now. You will not be able to see it again.
              </p>
            </div>

            <div className="rounded-xl border border-surface-2 bg-surface-2 p-3">
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs text-text-muted">{rotatedKey.name}</span>
              </div>
              <div className="flex items-center gap-2">
                <code
                  data-testid="rotated-key-value"
                  className="flex-1 min-w-0 break-words text-sm font-mono text-text-primary sm:whitespace-nowrap sm:break-normal"
                >
                  {rotatedKey.api_key}
                </code>
                <IconButton
                  variant="ghost"
                  size="md"
                  onClick={() => {
                    navigator.clipboard.writeText(rotatedKey.api_key)
                    setRotatedCopied(true)
                    setTimeout(() => setRotatedCopied(false), 3000)
                  }}
                  className="shrink-0 rounded-xl hover:bg-surface-3 hover:text-text-secondary"
                  title="Copy new secret"
                  aria-label="Copy new secret"
                  data-testid="rotated-key-copy"
                >
                  {rotatedCopied ? (
                    <Check size={16} className="text-semantic-success" />
                  ) : (
                    <Copy size={16} />
                  )}
                </IconButton>
              </div>
            </div>

            <Button
              className="w-full"
              onClick={() => { setRotatedKey(null); setRotatedCopied(false) }}
              data-testid="rotated-key-done"
            >
              Done
            </Button>
          </div>
        </div>
      )}

      {editingId && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/50" onClick={closeEdit} />
          <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent" data-testid="key-edit-modal">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-semibold text-text-primary">Edit API Key</h3>
              <IconButton variant="ghost" onClick={closeEdit} aria-label="Close" title="Close">
                <X size={16} />
              </IconButton>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Name</label>
              <input
                value={editForm.name}
                onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                data-testid="key-edit-name-input"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Description</label>
              <textarea
                value={editForm.description}
                onChange={(e) => setEditForm({ ...editForm, description: e.target.value })}
                placeholder="e.g. Production server backup automation, rotated 2026-Q3"
                rows={2}
                data-testid="key-edit-description-input"
                className="w-full resize-y rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Scopes</label>
              <ScopePicker
                value={editForm.scopes}
                onChange={(value) => setEditForm({ ...editForm, scopes: value })}
                placeholder="Add custom scope"
                testId="key-edit-scopes"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Allowed IPs (comma-separated, IP or CIDR)</label>
              <input
                value={editForm.allowed_ips}
                onChange={(e) => setEditForm({ ...editForm, allowed_ips: e.target.value })}
                placeholder="203.0.113.5, 198.51.100.0/24"
                data-testid="key-edit-allowed-ips-input"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Tier (optional)</label>
              <input
                value={editForm.tier}
                onChange={(e) => setEditForm({ ...editForm, tier: e.target.value })}
                placeholder="production, staging, dev"
                data-testid="key-edit-tier-input"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Expiration</label>
              <input
                type="number"
                min={1}
                max={365}
                value={editForm.expires_in_days}
                onChange={(e) => setEditForm({ ...editForm, expires_in_days: e.target.value })}
                disabled={editNeverExpires}
                placeholder="Expires in days (empty = unchanged)"
                data-testid="key-edit-expires-input"
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none btn-cta"
              />
              <label className="mt-1.5 flex cursor-pointer items-center gap-2 text-xs text-text-secondary">
                <input
                  type="checkbox"
                  checked={editNeverExpires}
                  onChange={(e) => setEditNeverExpires(e.target.checked)}
                  data-testid="key-edit-never-expires-toggle"
                  className="accent-brand-accent"
                />
                Never expires
                {(() => {
                  const editingKey = keys?.find((k) => k.key_id === editingId)
                  return editingKey?.expires_at ? (
                    <span className="text-text-muted">(currently: {formatDateTime(editingKey.expires_at)})</span>
                  ) : null
                })()}
              </label>
            </div>
            <div className="flex gap-3 pt-2">
              <Button variant="secondary" className="flex-1" onClick={closeEdit}>Cancel</Button>
              <Button
                className="flex-1"
                onClick={handleSaveEdit}
                loading={savingEdit}
                data-testid="key-edit-submit"
                icon={<Save size={16} />}
              >
                Save
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Token Claims policy editor - opened from the per-row
          KeyRound button. Renders above the create/edit form
          (z-50 modal) so the admin can move between editing
          the key metadata and its claim policy. */}
      {claimsKey && (
        <ApiKeyClaimsTab
          keyId={claimsKey.id}
          keyName={claimsKey.name}
          onClose={() => setClaimsKey(null)}
        />
      )}
    </div>
  )
}
