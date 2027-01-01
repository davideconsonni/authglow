import { useState } from 'react'
import { ChevronDown, ChevronRight, Plus, Save, Trash2, X } from 'lucide-react'
import { api } from '../../lib/api'
import { notify } from '../../stores/toastStore'
import { Banner } from '../../components/shared/Banner'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import {
  POLICY_HELPER_COPY,
  canonicalizeResourceUri,
  defaultPolicyForKind,
  type ClientAccessPolicy,
  type ResourceServer,
  type ResourceServerKind,
  type ResourceServerScope,
} from './resourceServerConfig'

export interface ResourceServerFormProps {
  server: ResourceServer | null
  onClose: () => void
  onSaved: () => unknown
}

interface ScopeRow {
  name: string
  display_name: string
  description: string
}

const EMPTY_SCOPE: ScopeRow = { name: '', display_name: '', description: '' }

export function ResourceServerForm({ server, onClose, onSaved }: ResourceServerFormProps) {
  const isEdit = !!server
  const [name, setName] = useState(server?.name ?? '')
  const [resourceUri, setResourceUri] = useState(server?.resource_uri ?? '')
  const [kind, setKind] = useState<ResourceServerKind>(server?.kind ?? 'mcp_server')
  const [description, setDescription] = useState(server?.description ?? '')
  const [policy, setPolicy] = useState<ClientAccessPolicy>(
    server?.client_access_policy ?? defaultPolicyForKind(server?.kind ?? 'mcp_server'),
  )
  const [scopes, setScopes] = useState<ScopeRow[]>(
    server?.allowed_scopes?.length
      ? server.allowed_scopes.map((scope) => ({
          name: scope.name,
          display_name: scope.display_name ?? '',
          description: scope.description ?? '',
        }))
      : [{ ...EMPTY_SCOPE }],
  )
  const [showAdvanced, setShowAdvanced] = useState(isEdit)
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
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  const preview = canonicalizeResourceUri(resourceUri)

  const handleKindChange = (nextKind: ResourceServerKind) => {
    setKind(nextKind)
    if (!isEdit) {
      setPolicy(defaultPolicyForKind(nextKind))
    }
  }

  const updateScope = (index: number, patch: Partial<ScopeRow>) => {
    setScopes((rows) => rows.map((row, i) => (i === index ? { ...row, ...patch } : row)))
  }

  const removeScope = (index: number) => {
    setScopes((rows) => rows.filter((_, i) => i !== index))
  }

  const addScope = () => {
    setScopes((rows) => [...rows, { ...EMPTY_SCOPE }])
  }

  const handleSubmit = async () => {
    setFormError(null)
    if (!name.trim()) {
      setFormError('Name is required.')
      return
    }
    if (!isEdit) {
      if (preview.error || !preview.canonical) {
        setFormError(preview.error ?? 'A valid canonical resource URI is required.')
        return
      }
    }
    const populatedScopes = scopes.filter(
      (row) => row.name.trim() || row.display_name.trim() || row.description.trim(),
    )
    for (const row of populatedScopes) {
      if (!row.name.trim()) {
        setFormError('Every scope row must have a scope name.')
        return
      }
    }
    let parsedLifetime: number | null = null
    if (lifetime.trim()) {
      const value = Number(lifetime)
      if (!Number.isInteger(value) || value < 300 || value > 86400) {
        setFormError('Access token lifetime must be between 300 and 86400 seconds.')
        return
      }
      parsedLifetime = value
    }

    const payload = {
      name: name.trim(),
      resource_uri: isEdit ? server!.resource_uri : preview.canonical,
      kind,
      description: description.trim() || null,
      client_access_policy: policy,
      allowed_scopes: populatedScopes.map<ResourceServerScope>((row) => ({
        name: row.name.trim(),
        display_name: row.display_name.trim() || null,
        description: row.description.trim(),
      })),
      introspection_client_id: introspectionClientId.trim() || null,
      logo_uri: logoUri.trim() || null,
      documentation_uri: documentationUri.trim() || null,
      policy_uri: policyUri.trim() || null,
      tos_uri: tosUri.trim() || null,
      access_token_lifetime: parsedLifetime,
    }

    setSaving(true)
    try {
      if (isEdit) {
        await api.put(`/api/resource-servers/${server!.resource_server_id}`, payload)
        notify.success('Resource Server updated.')
      } else {
        await api.post('/api/resource-servers', payload)
        notify.success('Resource Server created.')
      }
      await onSaved()
      onClose()
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to save Resource Server'
      setFormError(message)
      notify.error(message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-8"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div
        className="relative z-10 flex w-full max-w-2xl flex-col rounded-2xl border border-surface-2 bg-surface-1 shadow-glow-accent max-h-[calc(100vh-4rem)]"
        role="dialog"
        aria-label={isEdit ? 'Edit Resource Server' : 'New Resource Server'}
        data-testid="resource-server-form"
      >
        <div className="flex flex-shrink-0 items-center justify-between border-b border-surface-2 px-6 py-4">
          <h3 className="text-lg font-semibold text-text-primary">
            {isEdit ? 'Edit Resource Server' : 'New Resource Server'}
          </h3>
          <IconButton
            variant="ghost"
            onClick={onClose}
            className="rounded-lg p-1.5 hover:bg-surface-2 hover:text-text-secondary"
            aria-label="Close"
          >
            <X size={16} />
          </IconButton>
        </div>

        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          {formError && (
            <Banner variant="error" onDismiss={() => setFormError(null)} data-testid="resource-server-form-error">
              {formError}
            </Banner>
          )}

          <div>
            <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-name-input">
              Name
            </label>
            <input
              id="resource-name-input"
              data-testid="resource-name-input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={200}
              className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-uri-input">
              Resource URI
            </label>
            <input
              id="resource-uri-input"
              data-testid="resource-uri-input"
              value={resourceUri}
              onChange={(e) => setResourceUri(e.target.value)}
              disabled={isEdit}
              placeholder="https://mcp.example.com/mcp"
              className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 font-mono text-sm text-text-primary focus:border-brand-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
            />
            {isEdit ? (
              <p className="mt-1 text-xs text-text-muted">
                The canonical resource URI is immutable and can never be reused after deletion.
              </p>
            ) : resourceUri ? (
              preview.error ? (
                <p className="mt-1 text-xs text-semantic-error" data-testid="resource-uri-preview">
                  {preview.error}
                </p>
              ) : (
                <p className="mt-1 text-xs text-text-muted" data-testid="resource-uri-preview">
                  Canonical preview:{' '}
                  <code className="font-mono text-text-secondary">{preview.canonical}</code>
                </p>
              )
            ) : (
              <p className="mt-1 text-xs text-text-muted" data-testid="resource-uri-preview">
                HTTPS only; loopback HTTP is allowed only in explicit development mode. The URI is
                immutable after creation and permanently reserved after deletion.
              </p>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-kind-select">
                Kind
              </label>
              <select
                id="resource-kind-select"
                data-testid="resource-kind-select"
                value={kind}
                onChange={(e) => handleKindChange(e.target.value as ResourceServerKind)}
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none"
              >
                <option value="mcp_server">MCP Server</option>
                <option value="api">API</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-policy-select">
                Client access policy
              </label>
              <select
                id="resource-policy-select"
                data-testid="resource-policy-select"
                value={policy}
                onChange={(e) => setPolicy(e.target.value as ClientAccessPolicy)}
                className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none"
              >
                <option value="restricted">Restricted</option>
                <option value="any_client">Any client</option>
                <option value="disabled">Disabled (user-delegated flows)</option>
              </select>
            </div>
          </div>
          <p className="-mt-2 text-xs text-text-muted" data-testid="policy-helper-copy">
            {POLICY_HELPER_COPY}
          </p>

          <div>
            <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-description-input">
              Description
            </label>
            <textarea
              id="resource-description-input"
              data-testid="resource-description-input"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              maxLength={500}
              rows={2}
              className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary focus:border-brand-accent focus:outline-none"
            />
          </div>

          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="text-xs font-medium uppercase tracking-wider text-text-muted">
                Scopes
              </span>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                icon={<Plus size={14} />}
                onClick={addScope}
                data-testid="add-scope-btn"
              >
                Add scope
              </Button>
            </div>
            <div className="space-y-3">
              {scopes.map((scope, index) => (
                <div
                  key={index}
                  className="grid grid-cols-1 gap-2 rounded-xl border border-surface-2 p-3 sm:grid-cols-3"
                  data-testid={`scope-row-${index}`}
                >
                  <input
                    data-testid={`scope-name-input-${index}`}
                    value={scope.name}
                    onChange={(e) => updateScope(index, { name: e.target.value })}
                    placeholder="mcp:tools"
                    aria-label={`Scope name ${index + 1}`}
                    className="rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 font-mono text-xs text-text-primary focus:border-brand-accent focus:outline-none"
                  />
                  <input
                    data-testid={`scope-display-name-input-${index}`}
                    value={scope.display_name}
                    onChange={(e) => updateScope(index, { display_name: e.target.value })}
                    placeholder="Display name"
                    aria-label={`Scope display name ${index + 1}`}
                    className="rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-xs text-text-primary focus:border-brand-accent focus:outline-none"
                  />
                  <div className="flex items-center gap-2">
                    <input
                      data-testid={`scope-description-input-${index}`}
                      value={scope.description}
                      onChange={(e) => updateScope(index, { description: e.target.value })}
                      placeholder="Description shown on consent"
                      aria-label={`Scope description ${index + 1}`}
                      className="min-w-0 flex-1 rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-xs text-text-primary focus:border-brand-accent focus:outline-none"
                    />
                    <IconButton
                      variant="danger"
                      onClick={() => removeScope(index)}
                      title="Remove scope"
                      aria-label="Remove scope"
                      data-testid={`remove-scope-btn-${index}`}
                      className="hover:bg-transparent"
                    >
                      <Trash2 size={14} />
                    </IconButton>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-surface-2">
            <button
              type="button"
              onClick={() => setShowAdvanced((value) => !value)}
              data-testid="resource-server-advanced-toggle"
              aria-expanded={showAdvanced}
              className="flex w-full items-center gap-2 px-4 py-3 text-left text-sm font-medium text-text-primary hover:bg-surface-2/50"
            >
              {showAdvanced ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
              Advanced
            </button>
            {showAdvanced && (
              <div className="space-y-4 border-t border-surface-2 p-4" data-testid="resource-server-advanced-section">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-logo-uri">
                      Consent logo URL
                    </label>
                    <input
                      id="resource-logo-uri"
                      data-testid="resource-logo-uri-input"
                      value={logoUri}
                      onChange={(e) => setLogoUri(e.target.value)}
                      placeholder="https://cdn.example.com/logo.png"
                      className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-xs text-text-primary focus:border-brand-accent focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-documentation-uri">
                      Documentation URL
                    </label>
                    <input
                      id="resource-documentation-uri"
                      data-testid="resource-documentation-uri-input"
                      value={documentationUri}
                      onChange={(e) => setDocumentationUri(e.target.value)}
                      placeholder="https://docs.example.com"
                      className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-xs text-text-primary focus:border-brand-accent focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-policy-uri">
                      Policy URL
                    </label>
                    <input
                      id="resource-policy-uri"
                      data-testid="resource-policy-uri-input"
                      value={policyUri}
                      onChange={(e) => setPolicyUri(e.target.value)}
                      placeholder="https://example.com/privacy"
                      className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-xs text-text-primary focus:border-brand-accent focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-tos-uri">
                      Terms of service URL
                    </label>
                    <input
                      id="resource-tos-uri"
                      data-testid="resource-tos-uri-input"
                      value={tosUri}
                      onChange={(e) => setTosUri(e.target.value)}
                      placeholder="https://example.com/terms"
                      className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-xs text-text-primary focus:border-brand-accent focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-lifetime-input">
                      Access token lifetime (seconds)
                    </label>
                    <input
                      id="resource-lifetime-input"
                      data-testid="resource-lifetime-input"
                      type="number"
                      min={300}
                      max={86400}
                      value={lifetime}
                      onChange={(e) => setLifetime(e.target.value)}
                      placeholder="Default 15 minutes (900)"
                      className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-xs text-text-primary focus:border-brand-accent focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-text-muted" htmlFor="resource-introspection-client">
                      Introspection client ID
                    </label>
                    <input
                      id="resource-introspection-client"
                      data-testid="resource-introspection-client-input"
                      value={introspectionClientId}
                      onChange={(e) => setIntrospectionClientId(e.target.value)}
                      placeholder="Optional confidential client"
                      className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 font-mono text-xs text-text-primary focus:border-brand-accent focus:outline-none"
                    />
                  </div>
                </div>
                <p className="text-xs text-text-muted">
                  Without a linked introspection client the Resource Server operates in documented
                  JWKS-only mode. Consent appearance metadata is admin-configured only.
                </p>
              </div>
            )}
          </div>
        </div>

        <div className="flex flex-shrink-0 gap-3 border-t border-surface-2 px-6 py-4">
          <Button variant="secondary" className="flex-1" onClick={onClose}>
            Cancel
          </Button>
          <Button
            className="flex-1"
            onClick={handleSubmit}
            disabled={saving}
            loading={saving}
            icon={<Save size={16} />}
            data-testid="resource-server-save-btn"
          >
            {isEdit ? 'Save changes' : 'Create Resource Server'}
          </Button>
        </div>
      </div>
    </div>
  )
}
