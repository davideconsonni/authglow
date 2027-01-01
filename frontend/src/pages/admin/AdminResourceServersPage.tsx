import { useMemo, useState } from 'react'
import { Plus, Trash2, Edit, Server, ShieldCheck, ChevronDown, ChevronRight } from 'lucide-react'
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
  ResourceServer,
  ResourceServerCreatePayload,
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
  const [pageError, setPageError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)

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

      {formState && (
        <ResourceServerForm
          key={formState.server?.resource_server_id ?? 'create'}
          server={formState.mode === 'edit' ? formState.server : undefined}
          onClose={() => setFormState(null)}
          onSaved={async () => {
            setFormState(null)
            await refetch()
          }}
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
                    {canManage && (
                    <div className="flex gap-2">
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
                    </div>
                    )}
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

interface ResourceServerFormProps {
  server?: ResourceServer
  onClose: () => void
  onSaved: () => Promise<void> | void
}

export function ResourceServerForm({ server, onClose, onSaved }: ResourceServerFormProps) {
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
  const [introspectionClientId, setIntrospectionClientId] = useState(
    server?.introspection_client_id ?? '',
  )
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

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

  const handleSubmit = async () => {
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
      introspection_client_id: introspectionClientId.trim() || null,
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
        notify.success('Resource Server updated.')
      } else {
        await api.post('/api/resource-servers', payload)
        notify.success('Resource Server created.')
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
            <div>
              <label htmlFor="rs-introspection" className="mb-1 block text-xs font-medium text-text-muted">
                Introspection client ID
              </label>
              <Input
                id="rs-introspection"
                value={introspectionClientId}
                onChange={(event) => setIntrospectionClientId(event.target.value)}
                placeholder="Optional confidential client"
                data-testid="resource-server-introspection-client"
              />
            </div>
          </div>
        )}
      </div>

      <div className="flex justify-end gap-3">
        <Button variant="secondary" onClick={onClose}>
          Cancel
        </Button>
        <Button
          onClick={handleSubmit}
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
