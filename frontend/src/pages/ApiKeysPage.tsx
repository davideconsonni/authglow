// Per-row actions live in UserApiKeyList and keep the house convention:
//
//   rotate  → RefreshCw 14px, hover text-brand-accent
//   edit    → Pencil    14px, hover text-text-secondary
//   disable → Ban       14px, hover text-semantic-warning
//   enable  → RotateCcw 14px, hover text-semantic-success
//   delete  → Trash2    14px, hover text-semantic-error
import { useState } from 'react'
import { AlertTriangle, Key, Plus } from 'lucide-react'
import { api } from '../lib/api'
import { useApiQuery, useApiKeyInvalidation } from '../hooks/useApi'
import { queryKeys } from '../lib/queryKeys'
import { ConfirmDialog } from '../components/shared/ConfirmDialog'
import { RotateSecretDialog } from '../components/admin/RotateSecretDialog'
import { PageHeader } from '../components/layout/PageHeader'
import { parseScopeInput } from '../lib/scopes'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import { notify } from '../stores/toastStore'
import { UserApiKeyCreateDialog } from './UserApiKeyCreateDialog'
import { UserApiKeyEditDialog } from './UserApiKeyEditDialog'
import { UserApiKeyList } from './UserApiKeyList'
import { UserApiKeyRotatedDialog } from './UserApiKeyRotatedDialog'
import type { ApiKeyData, CreatedKey, EditForm } from './userApiKeyTypes'


export function ApiKeysPage() {
  useDocumentTitle('API Keys')
  const [showCreate, setShowCreate] = useState(false)
  const [newName, setNewName] = useState('')
  const [newDescription, setNewDescription] = useState('')
  const [newScopes, setNewScopes] = useState('read')
  const [newExpires, setNewExpires] = useState('')
  const [newAllowedIps, setNewAllowedIps] = useState('')
  const [newKey, setNewKey] = useState<string | null>(null)
  const [createdKeyInfo, setCreatedKeyInfo] = useState<CreatedKey | null>(null)
  const [copied, setCopied] = useState(false)
  const [revokeId, setRevokeId] = useState<string | null>(null)
  const [restoreId, setRestoreId] = useState<string | null>(null)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  // For the safeword delete dialog we want to show the key name
  // (not just the id) so the operator can confirm they're acting
  // on the right key.
  const [deleteName, setDeleteName] = useState<string>('')
  // Regenerate-secret flow: bounded to the same safeword dialog
  // shape as delete. The new plaintext is shown in a show-once
  // modal that mirrors the create-key modal.
  const [rotateId, setRotateId] = useState<string | null>(null)
  const [rotateName, setRotateName] = useState<string>('')
  const [rotatedKey, setRotatedKey] = useState<{
    api_key: string
    name: string
  } | null>(null)
  const [rotatedCopied, setRotatedCopied] = useState(false)
  const [creating, setCreating] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editForm, setEditForm] = useState<EditForm>({ name: '', description: '', scopes: '', allowed_ips: '', expires_in_days: '' })
  const [editNeverExpires, setEditNeverExpires] = useState(false)
  const [savingEdit, setSavingEdit] = useState(false)

  const { data: keys, refetch } = useApiQuery<ApiKeyData[]>(queryKeys.apiKeys.mine, '/api/keys')
  const { invalidateApiKeyLists } = useApiKeyInvalidation()

  const atRiskKeys = (keys ?? []).filter((k) => {
    if (!k.is_active) return false
    const noExpiry = !k.expires_at
    const unused90d = k.last_used_at && (Date.now() - new Date(k.last_used_at).getTime()) > 90 * 24 * 60 * 60 * 1000
    return noExpiry || unused90d
  })

  const handleCreate = async () => {
    setCreating(true)
    try {
      const { tokens: scopes, invalid } = parseScopeInput(newScopes)
      if (invalid.length > 0) {
        notify.error(`Invalid scope token(s): ${invalid.join(', ')} — scopes are space-separated (RFC 6749).`)
        return
      }
      const data = await api.post<CreatedKey>('/api/keys', {
        name: newName || 'My Key',
        description: newDescription.trim() || null,
        scopes,
        expires_in_days: newExpires ? parseInt(newExpires) : null,
        allowed_ips: newAllowedIps
          .split(',')
          .map((s: string) => s.trim())
          .filter(Boolean),
      })
      setNewKey(data.api_key)
      setCreatedKeyInfo(data)
      setNewName('')
      setNewDescription('')
      await refetch()
      invalidateApiKeyLists()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to create key')
    } finally {
      setCreating(false)
    }
  }

  const openEdit = (k: ApiKeyData) => {
    setEditingId(k.key_id)
    setEditForm({
      name: k.name,
      description: k.description || '',
      scopes: k.scopes.join(' '),
      allowed_ips: (k.allowed_ips || []).join(', '),
      expires_in_days: '',
    })
    setEditNeverExpires(!!k.never_expires || k.expires_at === null)
  }

  const closeEdit = () => {
    setEditingId(null)
    setEditForm({ name: '', description: '', scopes: '', allowed_ips: '', expires_in_days: '' })
    setEditNeverExpires(false)
  }

  const handleSaveEdit = async () => {
    if (!editingId) return
    const { tokens: scopes, invalid } = parseScopeInput(editForm.scopes)
    if (invalid.length > 0) {
      notify.error(`Invalid scope token(s): ${invalid.join(', ')} — scopes are space-separated (RFC 6749).`)
      return
    }
    setSavingEdit(true)
    try {
      await api.patch(`/api/keys/${editingId}`, {
        name: editForm.name,
        description: editForm.description.trim() || null,
        scopes,
        allowed_ips: editForm.allowed_ips
          .split(',')
          .map((s: string) => s.trim())
          .filter(Boolean),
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

  const handleCopy = () => {
    if (!newKey) return
    navigator.clipboard.writeText(newKey)
    setCopied(true)
    setTimeout(() => setCopied(false), 3000)
  }

  const handleRevoke = async () => {
    if (!revokeId) return
    try {
      await api.post(`/api/keys/${revokeId}/revoke`)
      setRevokeId(null)
      notify.success('Key deactivated.')
      await refetch()
      invalidateApiKeyLists()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to deactivate key')
    }
  }

  const handleRestore = async () => {
    if (!restoreId) return
    try {
      await api.patch(`/api/keys/${restoreId}`, { is_active: true })
      setRestoreId(null)
      notify.success('Key restored.')
      await refetch()
      invalidateApiKeyLists()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to restore key')
    }
  }

  // The destructive delete is now handled by <RotateSecretDialog>
  // with safeword confirmation. The onSuccess callback closes the
  // dialog and refetches the list.

  const closeCreate = () => {
    setShowCreate(false)
    setNewKey(null)
    setCreatedKeyInfo(null)
    setNewName('')
    setNewDescription('')
    setNewScopes('read')
    setNewExpires('')
    setNewAllowedIps('')
  }

  return (
    <div>
      <PageHeader
        title="API Keys"
        description="Manage API keys for programmatic access."
        actions={
          <button
            onClick={() => setShowCreate(true)}
            data-testid="create-api-key-btn"
            className="flex items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02] active:scale-[0.98]"
          >
            <Plus size={16} />
            Create Key
          </button>
        }
      />

      {atRiskKeys.length > 0 && (
        <div className="mb-4 flex items-start gap-3 rounded-xl border border-semantic-warning/20 bg-semantic-warning/5 px-4 py-3">
          <AlertTriangle size={16} className="shrink-0 text-semantic-warning mt-0.5" />
          <div>
            <p className="text-sm font-medium text-text-primary">
              {atRiskKeys.length} key{atRiskKeys.length !== 1 ? 's' : ''} may need attention
            </p>
            <p className="text-xs text-text-muted mt-0.5">
              {atRiskKeys.filter(k => !k.expires_at).length > 0 && 'Keys without expiration are a security risk. '}
              {atRiskKeys.filter(k => k.last_used_at && (Date.now() - new Date(k.last_used_at).getTime()) > 90 * 24 * 60 * 60 * 1000).length > 0 && 'Some keys have not been used in over 90 days.'}
            </p>
          </div>
        </div>
      )}

      {showCreate && (
        <UserApiKeyCreateDialog
          newName={newName}
          setNewName={setNewName}
          newDescription={newDescription}
          setNewDescription={setNewDescription}
          newScopes={newScopes}
          setNewScopes={setNewScopes}
          newExpires={newExpires}
          setNewExpires={setNewExpires}
          newAllowedIps={newAllowedIps}
          setNewAllowedIps={setNewAllowedIps}
          newKey={newKey}
          createdKeyInfo={createdKeyInfo}
          copied={copied}
          onCopy={handleCopy}
          creating={creating}
          onCreate={handleCreate}
          onClose={closeCreate}
        />
      )}


      {rotatedKey && (
        <UserApiKeyRotatedDialog
          rotatedKey={rotatedKey}
          copied={rotatedCopied}
          onCopy={() => {
            navigator.clipboard.writeText(rotatedKey.api_key)
            setRotatedCopied(true)
            setTimeout(() => setRotatedCopied(false), 3000)
          }}
          onClose={() => { setRotatedKey(null); setRotatedCopied(false) }}
        />
      )}


      {keys && keys.length > 0 ? (
        <UserApiKeyList
          keys={keys}
          onEdit={openEdit}
          onRevoke={setRevokeId}
          onRestore={setRestoreId}
          onRotate={(k) => { setRotateId(k.key_id); setRotateName(k.name) }}
          onDelete={(k) => { setDeleteId(k.key_id); setDeleteName(k.name) }}
        />
      ) : (
        <div className="rounded-2xl border border-surface-2 bg-surface-1 p-12 text-center">
          <Key className="mx-auto h-8 w-8 text-text-muted" />
          <h3 className="mt-3 text-sm font-semibold text-text-primary">No API keys</h3>
          <p className="mt-1 text-xs text-text-muted">Create your first API key for programmatic access.</p>
        </div>
      )}


      <ConfirmDialog open={!!revokeId} title="Deactivate API Key" message="The key will stop working immediately but you can reactivate it later." confirmLabel="Deactivate" variant="danger" onConfirm={handleRevoke} onCancel={() => setRevokeId(null)} />
      <ConfirmDialog open={!!restoreId} title="Reactivate API Key" message="This will make the key active again." confirmLabel="Reactivate" variant="danger" onConfirm={handleRestore} onCancel={() => setRestoreId(null)} />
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
          notify.success('Key deleted.')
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

      {editingId && (
        <UserApiKeyEditDialog
          form={editForm}
          setForm={setEditForm}
          neverExpires={editNeverExpires}
          setNeverExpires={setEditNeverExpires}
          currentExpiresAt={keys?.find((k) => k.key_id === editingId)?.expires_at ?? null}
          saving={savingEdit}
          onSubmit={handleSaveEdit}
          onClose={closeEdit}
        />
      )}

    </div>
  )
}
