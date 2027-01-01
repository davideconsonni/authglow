import { useMemo, useState } from 'react'
import { Plus, Trash2, Edit, Server, ShieldCheck, ChevronDown, ChevronRight, Users } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { Input } from '../../components/ui/Input'
import { Loader } from '../../components/ui/Loader'
import { Banner } from '../../components/shared/Banner'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { PageHeader } from '../../components/layout/PageHeader'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { useAuth } from '../../hooks/useAuth'
import { notify } from '../../stores/toastStore'
import { canonicalizeResourceUri } from '../../lib/resourceUri'
import type {
  ClientAccessPolicy,
  IntrospectionClientCandidate,
  ResourceServer,
  ResourceServerClientGrant,
  ResourceServerClientGrantCreatePayload,
  ResourceServerCreatePayload,
  ResourceServerIntrospectionClientResponse,
  ResourceServerKind,
  ResourceServerScope,
} from '../../types/resourceServer'

interface FormState {
  mode: 'create' | 'edit'
  server?: ResourceServer
}

interface ScopeDraft {
  name: string
  display_name: string
  description: string
}

const EMPTY_SCOPE: ScopeDraft = { name: '', display_name: '', description: '' }

function defaultPolicyForKind(kind: ResourceServerKind): ClientAccessPolicy {
  return kind === 'mcp_server' ? 'any_client' : 'restricted'
}

function formatResourceServerError(error: unknown): string {
  const raw = error instanceof Error ? error.message : String(error ?? 'Request failed')
  if (raw.includes('resource_uri_immutable')) {
    return 'Resource URI is immutable after creation (resource_uri_immutable). Edit the other fields instead.'
  }
  if (raw.includes('resource_uri_reserved')) {
    return `This Resource URI is reserved or already tombstoned and can never be reused (resource_uri_reserved). ${raw}`
  }
  if (raw.includes('resource_server_in_use') || raw.includes('cannot be deleted')) {
    return `${raw} — disable the Resource Server instead.`
  }
  return raw
}

function scopesFromServer(server: ResourceServer | undefined): ScopeDraft[] {
  if (!server?.allowed_scopes?.length) return [{ ...EMPTY_SCOPE }]
  return server.allowed_scopes.map((scope) => ({
    name: scope.name,
    display_name: scope.display_name ?? '',
    description: scope.description ?? '',
  }))
}

export function AdminResourceServersPage() {
  useDocumentTitle('Resource Servers')
  const { user } = useAuth()
  const canManage =
    !user || user.is_admin === true || (user.permissions ?? []).includes('resource_servers.manage')
  const { data, refetch, isLoading } = useApiQuery<ResourceServer[]>(
    queryKeys.resourceServers.list,
    '/api/resource-servers',
  )
  const servers = Array.isArray(data) ? data : []

  const [formState, setFormState] = useState<FormState | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ResourceServer | null>(null)
  const [grantsServer, setGrantsServer] = useState<ResourceServer | null>(null)
  const [pageError, setPageError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [introspectionSecret, setIntrospectionSecret] =
    useState<ResourceServerIntrospectionClientResponse | null>(null)

  const openCreate = () => {
    setPageError(null)
    setFormState({ mode: 'create' })
  }

  const openEdit = (server: ResourceServer) => {
    setPageError(null)
    setFormState({ mode: 'edit', server })
  }

  const handleToggle = async (server: ResourceServer) => {
    setBusyId(server.resource_server_id)
    setPageError(null)
    try {
      await api.post(
        `/api/resource-servers/${encodeURIComponent(server.resource_server_id)}/${server.is_active ? 'disable' : 'enable'}`,
      )
      notify.success(server.is_active ? 'Resource Server disabled.' : 'Resource Server enabled.')
      await refetch()
    } catch (error: unknown) {
      const message = formatResourceServerError(error)
      setPageError(message)
      notify.error(message)
    } finally {
      setBusyId(null)
    }
  }

  const handleDelete = async () => {
    if (!deleteTarget) return
    setPageError(null)
    try {
      await api.delete(`/api/resource-servers/${encodeURIComponent(deleteTarget.resource_server_id)}`)
      setDeleteTarget(null)
      notify.success('Resource Server deleted. Its URI is now permanently tombstoned.')
      await refetch()
    } catch (error: unknown) {
      const message = formatResourceServerError(error)
      setDeleteTarget(null)
      setPageError(message)
      notify.error(message)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Resource Servers"
        description="Catalog of APIs and MCP servers that accept AuthGlow-issued access tokens."
        actions={
          canManage ? (
            <Button
              icon={<Plus size={16} />}
              onClick={openCreate}
              data-testid="create-resource-server-btn"
            >
              Create Resource Server
            </Button>
          ) : undefined
        }
      />

      {pageError && (
        <Banner variant="error" data-testid="resource-server-error">
          {pageError}
        </Banner>
      )}

      {introspectionSecret && (
        <Banner
          variant="success"
          data-testid="introspection-secret-banner"
          onDismiss={() => setIntrospectionSecret(null)}
        >
          Dedicated introspection client{' '}
          <code className="font-mono">{introspectionSecret.client_id}</code> created. Copy the
          secret now — it is shown once:{' '}
          <code className="font-mono" data-testid="introspection-client-secret">
            {introspectionSecret.client_secret}
          </code>
        </Banner>
      )}

      {formState && (
        <ResourceServerForm
          key={formState.server?.resource_server_id ?? 'create'}
          server={formState.mode === 'edit' ? formState.server : undefined}
          onClose={() => setFormState(null)}
          onIntrospectionSecret={setIntrospectionSecret}
          onRefresh={async () => {
            await refetch()
          }}
          onSaved={async () => {
            setFormState(null)
            await refetch()
          }}
        />
      )}

      {grantsServer && (
        <ResourceServerGrantsPanel
          key={grantsServer.resource_server_id}
          server={grantsServer}
          canManage={canManage}
          onClose={() => setGrantsServer(null)}
        />
      )}

      {isLoading ? (
        <Loader size="md" className="py-8" />
      ) : servers.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-surface-2 bg-surface-1 py-16 text-center">
          <div className="rounded-2xl bg-surface-2 p-4">
            <Server className="h-8 w-8 text-text-muted" />
          </div>
          <h3 className="mt-4 text-lg font-semibold text-text-primary">No Resource Servers yet</h3>
          <p className="mt-2 max-w-sm text-sm text-text-muted">
            Register an MCP server or API to define its canonical audience and scopes.
          </p>
          {canManage && (
            <Button className="mt-6" icon={<Plus size={16} />} onClick={openCreate}>
              Create Resource Server
            </Button>
          )}
        </div>
      ) : (
        <div className="rounded-2xl border border-surface-2 bg-surface-1 overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-surface-2">
              <tr>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Name</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Resource URI</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Kind</th>
                <th className="hidden md:table-cell px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Scopes</th>
                <th className="hidden md:table-cell px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Access policy</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Status</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-2">
              {servers.map((server) => (
                <tr key={server.resource_server_id} data-testid="resource-server-row" className="hover:bg-surface-2/50">
                  <td className="px-4 py-2.5 text-sm font-medium text-text-primary">{server.name}</td>
                  <td className="px-4 py-2.5">
                    <code className="text-xs font-mono text-text-secondary break-all">{server.resource_uri}</code>
                  </td>
                  <td className="px-4 py-2.5">
                    <span className="inline-flex items-center gap-1 rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary">
                      {server.kind === 'mcp_server' ? (
                        <>
                          MCP Server
                          <span
                            className="rounded bg-brand-wash px-1.5 py-0.5 text-[10px] font-semibold uppercase text-brand-accent"
                            data-testid="mcp-badge"
                          >
                            MCP
                          </span>
                        </>
                      ) : (
                        'API'
                      )}
                    </span>
                  </td>
                  <td className="hidden md:table-cell px-4 py-2.5">
                    <div className="flex flex-wrap gap-1">
                      {(server.allowed_scopes ?? []).slice(0, 3).map((scope) => (
                        <span key={scope.name} className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary">
                          {scope.name}
                        </span>
                      ))}
                      {(server.allowed_scopes ?? []).length > 3 && (
                        <span className="text-xs text-text-muted">
                          +{server.allowed_scopes.length - 3} more
                        </span>
                      )}
                      {(server.allowed_scopes ?? []).length === 0 && (
                        <span className="text-xs text-text-muted">-</span>
                      )}
                    </div>
                  </td>
                  <td className="hidden md:table-cell px-4 py-2.5">
                    <span className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary">
                      {server.client_access_policy}
                    </span>
                  </td>
                  <td className="px-4 py-2.5">
                    {canManage ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={busyId === server.resource_server_id}
                      onClick={() => handleToggle(server)}
                      data-testid={`toggle-resource-server-${server.resource_server_id}`}
                      className={`min-h-11 rounded-lg px-3 py-1.5 text-xs font-medium ${
                        server.is_active
                          ? 'bg-semantic-success/10 text-semantic-success hover:bg-semantic-success/20'
                          : 'bg-semantic-error/10 text-semantic-error hover:bg-semantic-error/20'
                      }`}
                      icon={
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${
                            server.is_active ? 'bg-semantic-success' : 'bg-semantic-error'
                          }`}
                        />
                      }
                    >
                      {server.is_active ? 'Enabled' : 'Disabled'}
                    </Button>
                    ) : (
                      <span className="text-xs text-text-secondary">
                        {server.is_active ? 'Enabled' : 'Disabled'}
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="flex gap-2">
                      <IconButton
                        variant="ghost"
                        onClick={() => setGrantsServer(server)}
                        title="Client grants"
                        aria-label="Client grants"
                        data-testid={`grants-resource-server-${server.resource_server_id}`}
                      >
                        <Users size={14} />
                      </IconButton>
                      {canManage && (
                        <>
                          <IconButton
                            variant="ghost"
                            onClick={() => openEdit(server)}
                            title="Edit Resource Server"
                            aria-label="Edit Resource Server"
                            data-testid={`edit-resource-server-${server.resource_server_id}`}
                          >
                            <Edit size={14} />
                          </IconButton>
                          <IconButton
                            variant="danger"
                            onClick={() => setDeleteTarget(server)}
                            title="Delete Resource Server"
                            aria-label="Delete Resource Server"
                            data-testid={`delete-resource-server-${server.resource_server_id}`}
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

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Resource Server"
        message="This permanently tombstones the canonical Resource URI and removes its scopes and client grants. The URI can never be reused, not even after recreating a Resource Server. Delete is only allowed when no active consents or active grants reference it."
        confirmLabel="Delete"
        variant="danger"
        onConfirm={handleDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  )
}

interface ResourceServerGrantsPanelProps {
  server: ResourceServer
  canManage: boolean
  onClose: () => void
}

interface GrantFormState {
  mode: 'create' | 'edit'
  grant?: ResourceServerClientGrant
}

export function ResourceServerGrantsPanel({
  server,
  canManage,
  onClose,
}: ResourceServerGrantsPanelProps) {
  const { data, refetch, isLoading } = useApiQuery<ResourceServerClientGrant[]>(
    queryKeys.resourceServers.grants(server.resource_server_id),
    `/api/resource-servers/${encodeURIComponent(server.resource_server_id)}/client-grants`,
  )
  const grants = Array.isArray(data) ? data : []
  const [formState, setFormState] = useState<GrantFormState | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busyClientId, setBusyClientId] = useState<string | null>(null)

  const handleRevoke = async (grant: ResourceServerClientGrant) => {
    setError(null)
    setBusyClientId(grant.client_id)
    try {
      await api.delete(
        `/api/resource-servers/${encodeURIComponent(server.resource_server_id)}/client-grants/${encodeURIComponent(grant.client_id)}`,
      )
      notify.success('Client grant revoked (tombstone preserved).')
      await refetch()
    } catch (caught: unknown) {
      const message = caught instanceof Error ? caught.message : 'Failed to revoke grant'
      setError(message)
      notify.error(message)
    } finally {
      setBusyClientId(null)
    }
  }

  return (
    <section
      className="rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4"
      data-testid="resource-server-grants-panel"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-text-primary">Client grants</h2>
          <p className="mt-1 text-xs text-text-muted">
            Explicit grants for <span className="font-medium text-text-secondary">{server.name}</span>{' '}
            (<code className="font-mono">{server.resource_uri}</code>). Revoked grants remain as
            tombstones and never fall back to <code>any_client</code>.
          </p>
        </div>
        <div className="flex gap-2">
          {canManage && (
            <Button
              variant="secondary"
              size="sm"
              icon={<Plus size={14} />}
              onClick={() => setFormState({ mode: 'create' })}
              data-testid="add-client-grant-btn"
            >
              Add client grant
            </Button>
          )}
          <Button variant="ghost" size="sm" onClick={onClose} data-testid="close-grants-panel">
            Close
          </Button>
        </div>
      </div>

      {error && (
        <Banner variant="error" data-testid="client-grants-error">
          {error}
        </Banner>
      )}

      {formState && (
        <GrantForm
          key={formState.grant?.client_id ?? 'new-grant'}
          server={server}
          grant={formState.mode === 'edit' ? formState.grant : undefined}
          onClose={() => setFormState(null)}
          onSaved={async () => {
            setFormState(null)
            await refetch()
          }}
        />
      )}

      {isLoading ? (
        <Loader size="md" className="py-6" />
      ) : grants.length === 0 ? (
        <p className="text-sm text-text-muted" data-testid="no-client-grants">
          No client grants yet. With the current policy, user-delegated flows may still be allowed
          for <code>any_client</code>, but machine-to-machine always needs an explicit grant.
        </p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-surface-2">
          <table className="w-full">
            <thead className="border-b border-surface-2">
              <tr>
                <th className="px-3 py-2 text-left text-xs font-medium text-text-muted uppercase">Client</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-text-muted uppercase">Scopes</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-text-muted uppercase">Flows</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-text-muted uppercase">Status</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-2">
              {grants.map((grant) => (
                <tr key={grant.grant_id} data-testid="client-grant-row">
                  <td className="px-3 py-2 text-sm font-medium text-text-primary">
                    <code className="text-xs font-mono">{grant.client_id}</code>
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-1">
                      {grant.scopes.map((scope) => (
                        <span key={scope} className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary">
                          {scope}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="px-3 py-2 text-xs text-text-secondary">
                    <div className="flex flex-wrap gap-1">
                      {grant.allow_user_delegation && (
                        <span className="rounded-lg bg-brand-wash px-2 py-0.5 text-brand-accent">User delegation</span>
                      )}
                      {grant.allow_client_credentials && (
                        <span className="rounded-lg bg-semantic-info/10 px-2 py-0.5 text-semantic-info">Client credentials</span>
                      )}
                    </div>
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`inline-flex rounded-lg px-2 py-0.5 text-xs font-medium ${
                        grant.status === 'active'
                          ? 'bg-semantic-success/10 text-semantic-success'
                          : 'bg-semantic-error/10 text-semantic-error'
                      }`}
                      data-testid={`grant-status-${grant.client_id}`}
                    >
                      {grant.status}
                    </span>
                    {grant.status === 'revoked' && grant.revoked_reason && (
                      <p className="mt-1 text-xs text-text-muted">{grant.revoked_reason}</p>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    {canManage && (
                      <div className="flex gap-2">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setFormState({ mode: 'edit', grant })}
                          data-testid={`edit-grant-${grant.client_id}`}
                        >
                          {grant.status === 'revoked' ? 'Re-grant' : 'Edit'}
                        </Button>
                        {grant.status === 'active' && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={busyClientId === grant.client_id}
                            onClick={() => handleRevoke(grant)}
                            data-testid={`revoke-grant-${grant.client_id}`}
                            className="text-semantic-error hover:bg-semantic-error/10"
                          >
                            Revoke
                          </Button>
                        )}
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

interface GrantFormProps {
  server: ResourceServer
  grant?: ResourceServerClientGrant
  onClose: () => void
  onSaved: () => Promise<void> | void
}

export function GrantForm({ server, grant, onClose, onSaved }: GrantFormProps) {
  const [clientId, setClientId] = useState(grant?.client_id ?? '')
  const [scopes, setScopes] = useState<string[]>(grant?.scopes ?? [])
  const [allowUserDelegation, setAllowUserDelegation] = useState(
    grant?.allow_user_delegation ?? true,
  )
  const [allowClientCredentials, setAllowClientCredentials] = useState(
    grant?.allow_client_credentials ?? false,
  )
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const toggleScope = (name: string) => {
    setScopes((current) =>
      current.includes(name) ? current.filter((scope) => scope !== name) : [...current, name],
    )
  }

  const handleSubmit = async () => {
    setError(null)
    const trimmedClientId = clientId.trim()
    if (!trimmedClientId) {
      setError('Client ID is required.')
      return
    }
    if (scopes.length === 0) {
      setError('Select at least one scope.')
      return
    }
    if (!allowUserDelegation && !allowClientCredentials) {
      setError('Enable at least one flow (user delegation or client credentials).')
      return
    }
    const payload: ResourceServerClientGrantCreatePayload = {
      client_id: trimmedClientId,
      scopes,
      allow_user_delegation: allowUserDelegation,
      allow_client_credentials: allowClientCredentials,
    }
    setSaving(true)
    try {
      if (grant) {
        await api.put(
          `/api/resource-servers/${encodeURIComponent(server.resource_server_id)}/client-grants/${encodeURIComponent(trimmedClientId)}`,
          payload,
        )
        notify.success(grant.status === 'revoked' ? 'Client grant re-granted.' : 'Client grant updated.')
      } else {
        await api.post(
          `/api/resource-servers/${encodeURIComponent(server.resource_server_id)}/client-grants`,
          payload,
        )
        notify.success('Client grant created.')
      }
      await onSaved()
    } catch (caught: unknown) {
      const message = caught instanceof Error ? caught.message : 'Failed to save grant'
      setError(message)
      notify.error(message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="rounded-xl border border-surface-2 p-4 space-y-4" data-testid="grant-form">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-text-primary">
          {grant ? (grant.status === 'revoked' ? 'Re-grant client' : 'Edit client grant') : 'Add client grant'}
        </h3>
        <Button variant="ghost" size="sm" onClick={onClose} data-testid="cancel-grant">
          Cancel
        </Button>
      </div>

      {error && (
        <Banner variant="error" data-testid="grant-form-error">
          {error}
        </Banner>
      )}

      <div>
        <label htmlFor="grant-client-id" className="mb-1 block text-xs font-medium text-text-muted">
          Client ID
        </label>
        <Input
          id="grant-client-id"
          value={clientId}
          readOnly={!!grant}
          disabled={!!grant}
          onChange={(event) => setClientId(event.target.value)}
          placeholder="oauth-client-id"
          data-testid="grant-client-id-input"
        />
      </div>

      <fieldset>
        <legend className="mb-1 block text-xs font-medium text-text-muted">Scopes</legend>
        <div className="flex flex-wrap gap-2">
          {(server.allowed_scopes ?? []).map((scope) => (
            <label
              key={scope.name}
              className="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-surface-2 px-3 text-sm text-text-secondary"
            >
              <input
                type="checkbox"
                checked={scopes.includes(scope.name)}
                onChange={() => toggleScope(scope.name)}
                data-testid={`grant-scope-${scope.name}`}
              />
              <span className="font-mono text-xs">{scope.name}</span>
            </label>
          ))}
          {(server.allowed_scopes ?? []).length === 0 && (
            <p className="text-xs text-text-muted">Define Resource Server scopes before granting access.</p>
          )}
        </div>
      </fieldset>

      <div className="flex flex-wrap gap-4">
        <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 text-sm text-text-secondary">
          <input
            type="checkbox"
            checked={allowUserDelegation}
            onChange={(event) => setAllowUserDelegation(event.target.checked)}
            data-testid="grant-allow-user-delegation"
          />
          Allow user delegation
        </label>
        <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 text-sm text-text-secondary">
          <input
            type="checkbox"
            checked={allowClientCredentials}
            onChange={(event) => setAllowClientCredentials(event.target.checked)}
            data-testid="grant-allow-client-credentials"
          />
          Allow client credentials
        </label>
      </div>

      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={onClose} data-testid="cancel-grant-bottom">
          Cancel
        </Button>
        <Button onClick={handleSubmit} loading={saving} data-testid="save-grant">
          {grant?.status === 'revoked' ? 'Re-grant' : 'Save grant'}
        </Button>
      </div>
    </div>
  )
}


interface ResourceServerFormProps {
  server?: ResourceServer
  onClose: () => void
  onSaved: () => Promise<void> | void
  onIntrospectionSecret?: (response: ResourceServerIntrospectionClientResponse) => void
  onRefresh?: () => Promise<void> | void
}

export function ResourceServerForm({
  server,
  onClose,
  onSaved,
  onIntrospectionSecret,
  onRefresh,
}: ResourceServerFormProps) {
  const isEdit = !!server
  const [name, setName] = useState(server?.name ?? '')
  const [resourceUri, setResourceUri] = useState(server?.resource_uri ?? '')
  const [kind, setKind] = useState<ResourceServerKind>(server?.kind ?? 'mcp_server')
  const [description, setDescription] = useState(server?.description ?? '')
  const [policy, setPolicy] = useState<ClientAccessPolicy>(
    server?.client_access_policy ?? defaultPolicyForKind(server?.kind ?? 'mcp_server'),
  )
  const [policyTouched, setPolicyTouched] = useState(isEdit)
  const [scopes, setScopes] = useState<ScopeDraft[]>(scopesFromServer(server))
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [logoUri, setLogoUri] = useState(server?.logo_uri ?? '')
  const [documentationUri, setDocumentationUri] = useState(server?.documentation_uri ?? '')
  const [policyUri, setPolicyUri] = useState(server?.policy_uri ?? '')
  const [tosUri, setTosUri] = useState(server?.tos_uri ?? '')
  const [lifetime, setLifetime] = useState(
    server?.access_token_lifetime != null ? String(server.access_token_lifetime) : '',
  )
  const [linkedClientId, setLinkedClientId] = useState(server?.introspection_client_id ?? '')
  const [selectedClientId, setSelectedClientId] = useState(server?.introspection_client_id ?? '')
  const [introspectionClientName, setIntrospectionClientName] = useState('')
  const [introspectionBusy, setIntrospectionBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const { data: candidateData } = useApiQuery<IntrospectionClientCandidate[]>(
    queryKeys.resourceServers.introspectionClientCandidates,
    '/api/resource-servers/introspection-clients',
  )
  const candidates = Array.isArray(candidateData) ? candidateData : []

  const handleLinkExisting = async () => {
    if (!server || !selectedClientId) return
    setIntrospectionBusy(true)
    setError(null)
    try {
      const response = await api.post<ResourceServerIntrospectionClientResponse>(
        `/api/resource-servers/${encodeURIComponent(server.resource_server_id)}/introspection-client`,
        { client_id: selectedClientId },
      )
      setLinkedClientId(response.introspection_client_id)
      setSelectedClientId(response.introspection_client_id)
      notify.success('Introspection client linked.')
      await onRefresh?.()
    } catch (caught: unknown) {
      const message = formatResourceServerError(caught)
      setError(message)
      notify.error(message)
    } finally {
      setIntrospectionBusy(false)
    }
  }

  const handleUnlink = async () => {
    if (!server) return
    setIntrospectionBusy(true)
    setError(null)
    try {
      await api.delete(
        `/api/resource-servers/${encodeURIComponent(server.resource_server_id)}/introspection-client`,
      )
      setLinkedClientId('')
      setSelectedClientId('')
      notify.success('Introspection client unlinked — introspection disabled (JWKS-only mode).')
      await onRefresh?.()
    } catch (caught: unknown) {
      const message = formatResourceServerError(caught)
      setError(message)
      notify.error(message)
    } finally {
      setIntrospectionBusy(false)
    }
  }

  const uriPreview = useMemo(() => {
    if (isEdit) {
      return { ok: true as const, canonical: server?.resource_uri ?? resourceUri }
    }
    if (!resourceUri.trim()) return null
    return canonicalizeResourceUri(resourceUri)
  }, [isEdit, resourceUri, server?.resource_uri])

  const handleKindChange = (nextKind: ResourceServerKind) => {
    setKind(nextKind)
    if (!policyTouched) {
      setPolicy(defaultPolicyForKind(nextKind))
    }
  }

  const updateScope = (index: number, field: keyof ScopeDraft, value: string) => {
    setScopes((current) =>
      current.map((scope, i) => (i === index ? { ...scope, [field]: value } : scope)),
    )
  }

  const addScope = () => setScopes((current) => [...current, { ...EMPTY_SCOPE }])
  const removeScope = (index: number) =>
    setScopes((current) => current.filter((_, i) => i !== index))

  const handleSubmit = async (createDedicated = false) => {
    setError(null)
    if (!name.trim()) {
      setError('Name is required.')
      return
    }
    let canonicalUri: string | undefined
    if (!isEdit) {
      const preview = canonicalizeResourceUri(resourceUri)
      if (!preview.ok) {
        setError(`Invalid resource URI: ${preview.error}`)
        return
      }
      canonicalUri = preview.canonical
    }

    const allowedScopes: ResourceServerScope[] = scopes
      .filter((scope) => scope.name.trim().length > 0)
      .map((scope) => ({
        name: scope.name.trim(),
        display_name: scope.display_name.trim() || null,
        description: scope.description.trim() || scope.display_name.trim() || scope.name.trim(),
      }))

    let parsedLifetime: number | null = null
    if (lifetime.trim()) {
      const value = Number(lifetime)
      if (!Number.isInteger(value) || value < 300 || value > 86400) {
        setError('Access token lifetime must be an integer between 300 and 86400 seconds.')
        return
      }
      parsedLifetime = value
    }

    const payload: ResourceServerCreatePayload = {
      name: name.trim(),
      description: description.trim() || null,
      kind,
      client_access_policy: policy,
      allowed_scopes: allowedScopes,
      introspection_client_id: isEdit
        ? linkedClientId || null
        : createDedicated
          ? null
          : selectedClientId || null,
      logo_uri: logoUri.trim() || null,
      documentation_uri: documentationUri.trim() || null,
      policy_uri: policyUri.trim() || null,
      tos_uri: tosUri.trim() || null,
      access_token_lifetime: parsedLifetime,
    }
    if (!isEdit) payload.resource_uri = canonicalUri

    setSaving(true)
    try {
      if (isEdit && server) {
        await api.put(`/api/resource-servers/${encodeURIComponent(server.resource_server_id)}`, payload)
        if (createDedicated) {
          await createDedicatedClient(server.resource_server_id)
        } else {
          notify.success('Resource Server updated.')
        }
      } else {
        const created = await api.post<ResourceServer>('/api/resource-servers', payload)
        if (createDedicated && created?.resource_server_id) {
          await createDedicatedClient(created.resource_server_id)
        } else {
          notify.success('Resource Server created.')
        }
      }
      await onSaved()
    } catch (err: unknown) {
      const message = formatResourceServerError(err)
      setError(message)
      notify.error(message)
    } finally {
      setSaving(false)
    }
  }

  const createDedicatedClient = async (resourceServerId: string) => {
    const response = await api.post<ResourceServerIntrospectionClientResponse>(
      `/api/resource-servers/${encodeURIComponent(resourceServerId)}/introspection-client`,
      {
        create_dedicated: true,
        client_name: introspectionClientName.trim() || undefined,
      },
    )
    setLinkedClientId(response.introspection_client_id)
    setSelectedClientId(response.introspection_client_id)
    onIntrospectionSecret?.(response)
    notify.success('Dedicated introspection client created — copy the secret now.')
  }

  return (
    <div
      className="rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-5"
      data-testid="resource-server-form"
    >
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-text-primary">
          {isEdit ? 'Edit Resource Server' : 'Create Resource Server'}
        </h2>
        <Button variant="ghost" size="sm" onClick={onClose} data-testid="cancel-resource-server">
          Cancel
        </Button>
      </div>

      {error && (
        <Banner variant="error" data-testid="resource-server-form-error">
          {error}
        </Banner>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label htmlFor="rs-name" className="mb-1 block text-xs font-medium text-text-muted">
            Name
          </label>
          <Input
            id="rs-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Example MCP Server"
            data-testid="resource-server-name-input"
          />
        </div>

        <div>
          <label htmlFor="rs-kind" className="mb-1 block text-xs font-medium text-text-muted">
            Kind
          </label>
          <select
            id="rs-kind"
            value={kind}
            onChange={(event) => handleKindChange(event.target.value as ResourceServerKind)}
            data-testid="resource-server-kind-select"
            className="w-full rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none"
          >
            <option value="mcp_server">MCP Server</option>
            <option value="api">API</option>
          </select>
        </div>
      </div>

      <div>
        <label htmlFor="rs-uri" className="mb-1 block text-xs font-medium text-text-muted">
          Resource URI
        </label>
        <Input
          id="rs-uri"
          value={resourceUri}
          readOnly={isEdit}
          disabled={isEdit}
          onChange={(event) => setResourceUri(event.target.value)}
          placeholder="https://mcp.example.com/mcp"
          data-testid="resource-server-uri-input"
        />
        {isEdit && (
          <p className="mt-1 text-xs text-text-muted">
            The canonical Resource URI is immutable after creation and cannot be reused after deletion.
          </p>
        )}
        {!isEdit && (
          <div className="mt-2" data-testid="canonical-uri-preview">
            {uriPreview && uriPreview.ok && (
              <p className="text-xs text-text-secondary">
                Canonical preview: <code className="font-mono text-text-primary">{uriPreview.canonical}</code>
              </p>
            )}
            {uriPreview && !uriPreview.ok && (
              <p className="text-xs text-semantic-error" role="alert">
                {uriPreview.error}
              </p>
            )}
          </div>
        )}
      </div>

      <div>
        <label htmlFor="rs-description" className="mb-1 block text-xs font-medium text-text-muted">
          Description
        </label>
        <textarea
          id="rs-description"
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          rows={2}
          maxLength={500}
          placeholder="Shown to users on the consent screen"
          data-testid="resource-server-description-input"
          className="w-full rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
        />
      </div>

      <div>
        <label htmlFor="rs-policy" className="mb-1 block text-xs font-medium text-text-muted">
          Client access policy
        </label>
        <select
          id="rs-policy"
          value={policy}
          onChange={(event) => {
            setPolicyTouched(true)
            setPolicy(event.target.value as ClientAccessPolicy)
          }}
          data-testid="resource-server-policy-select"
          className="w-full rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none"
        >
          <option value="restricted">Restricted — explicit client grants required</option>
          <option value="any_client">Any client — user-delegated flows allowed for any client</option>
          <option value="disabled">Disabled — block user-delegated flows only</option>
        </select>
        <p className="mt-1 text-xs text-text-muted" data-testid="policy-helper-text">
          This policy governs user-delegated flows only. User consent is still required for
          <strong> any_client</strong>. <strong>disabled</strong> blocks user-delegated flows but does
          not block a valid explicit M2M grant (allow_client_credentials). Disabling the Resource
          Server (<code>is_active=false</code>) blocks all flows including M2M.
        </p>
      </div>

      <div className="space-y-2" data-testid="resource-server-scopes">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-text-primary">Scopes</h3>
          <Button variant="secondary" size="sm" onClick={addScope} data-testid="add-scope-btn">
            Add scope
          </Button>
        </div>
        {scopes.map((scope, index) => (
          <div key={index} className="grid gap-2 rounded-xl border border-surface-2 p-3 md:grid-cols-3">
            <Input
              aria-label={`Scope ${index + 1} name`}
              value={scope.name}
              onChange={(event) => updateScope(index, 'name', event.target.value)}
              placeholder="mcp:tools"
              data-testid={`scope-name-${index}`}
            />
            <Input
              aria-label={`Scope ${index + 1} display name`}
              value={scope.display_name}
              onChange={(event) => updateScope(index, 'display_name', event.target.value)}
              placeholder="Display name"
              data-testid={`scope-display-name-${index}`}
            />
            <div className="flex gap-2">
              <Input
                aria-label={`Scope ${index + 1} description`}
                value={scope.description}
                onChange={(event) => updateScope(index, 'description', event.target.value)}
                placeholder="User-facing description"
                data-testid={`scope-description-${index}`}
              />
              {scopes.length > 1 && (
                <IconButton
                  variant="danger"
                  aria-label={`Remove scope ${index + 1}`}
                  title="Remove scope"
                  onClick={() => removeScope(index)}
                >
                  <Trash2 size={14} />
                </IconButton>
              )}
            </div>
          </div>
        ))}
      </div>

      <div>
        <button
          type="button"
          onClick={() => setAdvancedOpen((open) => !open)}
          aria-expanded={advancedOpen}
          data-testid="resource-server-advanced-toggle"
          className="flex min-h-11 items-center gap-2 rounded-lg text-sm font-semibold text-text-primary hover:text-brand-accent"
        >
          {advancedOpen ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
          Advanced
        </button>
        {advancedOpen && (
          <div
            className="mt-3 grid gap-4 rounded-xl border border-surface-2 p-4 md:grid-cols-2"
            data-testid="resource-server-advanced"
          >
            <div>
              <label htmlFor="rs-logo" className="mb-1 block text-xs font-medium text-text-muted">
                Logo URL
              </label>
              <Input
                id="rs-logo"
                value={logoUri}
                onChange={(event) => setLogoUri(event.target.value)}
                placeholder="https://example.com/logo.png"
                data-testid="resource-server-logo-uri"
              />
            </div>
            <div>
              <label htmlFor="rs-doc" className="mb-1 block text-xs font-medium text-text-muted">
                Documentation URL
              </label>
              <Input
                id="rs-doc"
                value={documentationUri}
                onChange={(event) => setDocumentationUri(event.target.value)}
                placeholder="https://docs.example.com"
                data-testid="resource-server-documentation-uri"
              />
            </div>
            <div>
              <label htmlFor="rs-policy-uri" className="mb-1 block text-xs font-medium text-text-muted">
                Privacy policy URL
              </label>
              <Input
                id="rs-policy-uri"
                value={policyUri}
                onChange={(event) => setPolicyUri(event.target.value)}
                placeholder="https://example.com/privacy"
                data-testid="resource-server-policy-uri"
              />
            </div>
            <div>
              <label htmlFor="rs-tos" className="mb-1 block text-xs font-medium text-text-muted">
                Terms of service URL
              </label>
              <Input
                id="rs-tos"
                value={tosUri}
                onChange={(event) => setTosUri(event.target.value)}
                placeholder="https://example.com/terms"
                data-testid="resource-server-tos-uri"
              />
            </div>
            <div>
              <label htmlFor="rs-lifetime" className="mb-1 block text-xs font-medium text-text-muted">
                Access token lifetime (seconds)
              </label>
              <Input
                id="rs-lifetime"
                type="number"
                min={300}
                max={86400}
                value={lifetime}
                onChange={(event) => setLifetime(event.target.value)}
                placeholder="900"
                data-testid="resource-server-lifetime"
              />
              <p className="mt-1 text-xs text-text-muted">
                Optional 300–86400 seconds. Overrides the 15-minute default for bound tokens.
              </p>
            </div>
            <div className="space-y-3 md:col-span-2" data-testid="introspection-client-section">
              <div>
                <h4 className="text-sm font-semibold text-text-primary">
                  Introspection client (RFC 7662)
                </h4>
                <p className="mt-1 text-xs text-text-muted" data-testid="introspection-client-help">
                  Bound introspection requires a linked active confidential client. With no linked
                  client, introspection is disabled for this resource (JWKS-only mode).
                </p>
              </div>

              {isEdit && linkedClientId && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-surface-2 bg-surface-2/40 p-3">
                  <span className="text-xs text-text-secondary">
                    Linked client:{' '}
                    <code className="font-mono text-text-primary" data-testid="linked-introspection-client">
                      {linkedClientId}
                    </code>
                  </span>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={handleUnlink}
                    disabled={introspectionBusy}
                    data-testid="unlink-introspection-client"
                    className="text-semantic-error hover:bg-semantic-error/10"
                  >
                    Unlink
                  </Button>
                </div>
              )}

              <div>
                <label
                  htmlFor="rs-introspection-select"
                  className="mb-1 block text-xs font-medium text-text-muted"
                >
                  Existing active confidential client
                </label>
                <div className="flex flex-wrap gap-2">
                  <select
                    id="rs-introspection-select"
                    value={selectedClientId}
                    onChange={(event) => setSelectedClientId(event.target.value)}
                    data-testid="resource-server-introspection-client-select"
                    className="min-w-0 flex-1 rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none"
                  >
                    <option value="">No linked client (JWKS-only mode)</option>
                    {candidates.map((candidate) => (
                      <option key={candidate.client_id} value={candidate.client_id}>
                        {candidate.client_name} ({candidate.client_id})
                      </option>
                    ))}
                    {linkedClientId &&
                      !candidates.some((candidate) => candidate.client_id === linkedClientId) && (
                        <option value={linkedClientId}>{linkedClientId}</option>
                      )}
                  </select>
                  {isEdit && (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={handleLinkExisting}
                      loading={introspectionBusy}
                      disabled={!selectedClientId || selectedClientId === linkedClientId}
                      data-testid="link-introspection-client"
                    >
                      Link selected client
                    </Button>
                  )}
                </div>
                {(!isEdit ? !selectedClientId : !linkedClientId) && (
                  <p className="mt-1 text-xs text-text-muted" data-testid="jwks-only-note">
                    No linked client — this resource is in JWKS-only mode; RFC 7662 introspection
                    returns inactive for its bound tokens.
                  </p>
                )}
              </div>

              <div>
                <label
                  htmlFor="rs-introspection-create-name"
                  className="mb-1 block text-xs font-medium text-text-muted"
                >
                  Or create a dedicated confidential client
                </label>
                <div className="flex flex-wrap gap-2">
                  <Input
                    id="rs-introspection-create-name"
                    value={introspectionClientName}
                    onChange={(event) => setIntrospectionClientName(event.target.value)}
                    placeholder="Example MCP Introspection"
                    data-testid="introspection-client-name-input"
                    className="min-w-0 flex-1"
                  />
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => handleSubmit(true)}
                    loading={saving}
                    data-testid="create-dedicated-introspection-client"
                  >
                    Create dedicated client
                  </Button>
                </div>
                <p className="mt-1 text-xs text-text-muted">
                  Creates a confidential client linked 1:1 to this Resource Server. The client
                  secret is shown once after creation.
                </p>
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="flex justify-end gap-3">
        <Button variant="secondary" onClick={onClose}>
          Cancel
        </Button>
        <Button
          onClick={() => handleSubmit()}
          loading={saving}
          data-testid="save-resource-server"
          icon={<ShieldCheck size={16} />}
        >
          {isEdit ? 'Save Changes' : 'Create Resource Server'}
        </Button>
      </div>
    </div>
  )
}
