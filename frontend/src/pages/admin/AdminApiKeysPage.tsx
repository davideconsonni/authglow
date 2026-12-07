import { useState } from 'react'
import { Key, Plus } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery, useApiKeyInvalidation } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { RotateSecretDialog } from '../../components/admin/RotateSecretDialog'
import { ApiKeyClaimsTab } from '../../components/admin/ApiKeyClaimsTab'
import { Button } from '../../components/ui/Button'
import { Loader } from '../../components/ui/Loader'
import { SearchInput } from '../../components/ui/SearchInput'
import { PageHeader } from '../../components/layout/PageHeader'
import { parseScopeInput } from '../../lib/scopes'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { notify } from '../../stores/toastStore'
import { AdminApiKeysTable } from './AdminApiKeysTable'
import { ApiKeyCreateDialog } from './ApiKeyCreateDialog'
import { ApiKeyCreatedDialog } from './ApiKeyCreatedDialog'
import { ApiKeyEditDialog } from './ApiKeyEditDialog'
import { ApiKeyRotatedDialog } from './ApiKeyRotatedDialog'
import {
  initialCreateForm,
  initialEditForm,
  type ApiKeyData,
  type CreatedKey,
  type CreateForm,
  type EditForm,
  type RotatedKey,
} from './adminApiKeyTypes'

export function AdminApiKeysPage() {
  useDocumentTitle('Admin API Keys')
  const [search, setSearch] = useState('')
  const [revokeId, setRevokeId] = useState<string | null>(null)
  const [restoreId, setRestoreId] = useState<string | null>(null)
  // For the safeword delete dialog we surface the key name to
  // the operator so they can confirm they are acting on the
  // right record.
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [deleteName, setDeleteName] = useState<string>('')
  // Regenerate-secret flow: bounded to the same safeword dialog
  // shape as delete. The new plaintext is shown in a show-once
  // modal that mirrors ``createdKey``.
  const [rotateId, setRotateId] = useState<string | null>(null)
  const [rotateName, setRotateName] = useState<string>('')
  const [cleaning, setCleaning] = useState(false)
  const [showCreate, setShowCreate] = useState(false)
  const [form, setForm] = useState<CreateForm>(initialCreateForm)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [createdKey, setCreatedKey] = useState<CreatedKey | null>(null)
  const [copied, setCopied] = useState(false)
  // Holds the freshly-rotated API key (plaintext only, shown once).
  const [rotatedKey, setRotatedKey] = useState<RotatedKey | null>(null)
  const [rotatedCopied, setRotatedCopied] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editForm, setEditForm] = useState<EditForm>(initialEditForm)
  const [editNeverExpires, setEditNeverExpires] = useState(false)
  const [savingEdit, setSavingEdit] = useState(false)
  // Token Claims policy editor modal - opened from the per-row
  // KeyRound button. Tracks the key so the modal can call the
  // /api/admin/api-keys/{id}/claim-policy endpoint.
  const [claimsKey, setClaimsKey] = useState<{ id: string; name: string } | null>(null)

  const queryParam = search ? `?q=${encodeURIComponent(search)}` : ''
  const { data, refetch, isLoading } = useApiQuery<ApiKeyData[] | { items?: ApiKeyData[]; keys?: ApiKeyData[] }>(
    queryKeys.apiKeys.admin(search),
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
      notify.error(err instanceof Error ? err.message : 'Failed to revoke key')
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
      notify.error(err instanceof Error ? err.message : 'Failed to restore key')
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
        setFormError(`Invalid scope token(s): ${invalid.join(', ')} - scopes are space-separated (RFC 6749).`)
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
      setForm(initialCreateForm)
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
    setEditForm(initialEditForm)
    setEditNeverExpires(false)
  }

  const handleSaveEdit = async () => {
    if (!editingId) return
    const { tokens: editScopes, invalid } = parseScopeInput(editForm.scopes)
    if (invalid.length > 0) {
      notify.error(`Invalid scope token(s): ${invalid.join(', ')} - scopes are space-separated (RFC 6749).`)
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

  const closeRotatedKey = () => {
    setRotatedKey(null)
    setRotatedCopied(false)
  }

  const closeCreate = () => {
    setShowCreate(false)
    setForm(initialCreateForm)
    setFormError(null)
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
        <AdminApiKeysTable
          keys={keys}
          onEdit={openEdit}
          onClaims={(k) => setClaimsKey({ id: k.key_id, name: k.name })}
          onRevoke={setRevokeId}
          onRestore={setRestoreId}
          onRotate={(k) => { setRotateId(k.key_id); setRotateName(k.name) }}
          onDelete={(k) => { setDeleteId(k.key_id); setDeleteName(k.name) }}
        />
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
        <ApiKeyCreateDialog
          form={form}
          onFormChange={setForm}
          error={formError}
          onDismissError={() => setFormError(null)}
          saving={saving}
          onSubmit={handleCreate}
          onClose={closeCreate}
        />
      )}

      {createdKey && (
        <ApiKeyCreatedDialog
          createdKey={createdKey}
          copied={copied}
          onCopy={handleCopyKey}
          onClose={closeCreatedKey}
        />
      )}

      {rotatedKey && (
        <ApiKeyRotatedDialog
          rotatedKey={rotatedKey}
          copied={rotatedCopied}
          onCopy={() => {
            navigator.clipboard.writeText(rotatedKey.api_key)
            setRotatedCopied(true)
            setTimeout(() => setRotatedCopied(false), 3000)
          }}
          onClose={closeRotatedKey}
        />
      )}

      {editingId && (
        <ApiKeyEditDialog
          form={editForm}
          onFormChange={setEditForm}
          neverExpires={editNeverExpires}
          onNeverExpiresChange={setEditNeverExpires}
          currentExpiresAt={keys.find((k) => k.key_id === editingId)?.expires_at ?? null}
          saving={savingEdit}
          onSubmit={handleSaveEdit}
          onClose={closeEdit}
        />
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
