import { useState } from 'react'
import { Edit, Plus, Server, Trash2 } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { Banner } from '../../components/shared/Banner'
import { PageHeader } from '../../components/layout/PageHeader'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { notify } from '../../stores/toastStore'
import { ResourceServerForm } from './ResourceServerForm'
import type { ResourceServer } from './resourceServerConfig'

const POLICY_LABELS: Record<string, string> = {
  restricted: 'Restricted',
  any_client: 'Any client',
  disabled: 'Disabled (user-delegated)',
}

export function AdminResourceServersPage() {
  useDocumentTitle('Resource Servers')
  const [formServer, setFormServer] = useState<ResourceServer | 'create' | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ResourceServer | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const { data, refetch } = useApiQuery<ResourceServer[]>(
    queryKeys.resourceServers.list,
    '/api/resource-servers',
  )
  const servers: ResourceServer[] = Array.isArray(data)
    ? data
    : ((data as { items?: ResourceServer[] } | undefined)?.items ?? [])

  const handleToggle = async (server: ResourceServer) => {
    setActionError(null)
    try {
      await api.post(
        `/api/resource-servers/${server.resource_server_id}/${server.is_active ? 'disable' : 'enable'}`,
      )
      await refetch()
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to update Resource Server'
      setActionError(message)
      notify.error(message)
    }
  }

  const handleDelete = async () => {
    if (!deleteTarget) return
    setActionError(null)
    try {
      await api.delete(`/api/resource-servers/${deleteTarget.resource_server_id}`)
      setDeleteTarget(null)
      notify.success('Resource Server deleted; its canonical URI is permanently tombstoned.')
      await refetch()
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to delete Resource Server'
      setActionError(message)
      notify.error(message)
      setDeleteTarget(null)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Resource Servers"
        description="OAuth 2.1 / MCP resource servers: canonical audience URIs, scopes and client access policy."
        actions={
          <Button
            icon={<Plus size={16} />}
            onClick={() => setFormServer('create')}
            data-testid="create-resource-server-btn"
          >
            Create Resource Server
          </Button>
        }
      />

      {actionError && (
        <Banner variant="error" onDismiss={() => setActionError(null)} data-testid="resource-server-page-error">
          {actionError}
        </Banner>
      )}

      {servers.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-surface-2 bg-surface-1 py-16 text-center">
          <div className="rounded-2xl bg-surface-2 p-4">
            <Server className="h-8 w-8 text-text-muted" />
          </div>
          <h3 className="mt-4 text-lg font-semibold text-text-primary">No Resource Servers yet</h3>
          <p className="mt-2 max-w-sm text-sm text-text-muted">
            Register the canonical resource URI of an MCP server or API to issue resource-bound
            access tokens.
          </p>
          <Button className="mt-6" icon={<Plus size={16} />} onClick={() => setFormServer('create')}>
            Create Resource Server
          </Button>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-surface-2 bg-surface-1">
          <table className="w-full">
            <thead className="border-b border-surface-2">
              <tr>
                <th className="px-4 py-2.5 text-left text-xs font-medium uppercase text-text-muted">Name</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium uppercase text-text-muted">Resource URI</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium uppercase text-text-muted">Kind</th>
                <th className="hidden px-4 py-2.5 text-left text-xs font-medium uppercase text-text-muted md:table-cell">Scopes</th>
                <th className="hidden px-4 py-2.5 text-left text-xs font-medium uppercase text-text-muted lg:table-cell">Access policy</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium uppercase text-text-muted">Status</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-2">
              {servers.map((server, idx) => (
                <tr key={server.resource_server_id || idx} className="hover:bg-surface-2/50">
                  <td className="px-4 py-2.5 text-sm font-medium text-text-primary">
                    <div>{server.name}</div>
                    {server.description && (
                      <div className="text-xs text-text-muted">{server.description}</div>
                    )}
                  </td>
                  <td className="px-4 py-2.5">
                    <code className="text-xs font-mono text-text-secondary">{server.resource_uri}</code>
                  </td>
                  <td className="px-4 py-2.5">
                    <span className="inline-flex items-center gap-1 rounded-lg bg-surface-2 px-2 py-0.5 text-xs font-medium text-text-secondary">
                      {server.kind === 'mcp_server' ? 'MCP Server' : 'API'}
                    </span>
                    {server.kind === 'mcp_server' && (
                      <span
                        data-testid={`mcp-badge-${server.resource_server_id}`}
                        className="ml-1 inline-flex rounded-lg bg-brand-wash px-1.5 py-0.5 text-xs font-semibold text-brand-accent"
                      >
                        MCP
                      </span>
                    )}
                  </td>
                  <td className="hidden px-4 py-2.5 md:table-cell">
                    <div className="flex max-w-[220px] flex-wrap gap-1">
                      {(server.allowed_scopes || []).slice(0, 3).map((scope) => (
                        <span
                          key={scope.name}
                          className="rounded-lg bg-surface-2 px-2 py-0.5 font-mono text-xs text-text-secondary"
                        >
                          {scope.name}
                        </span>
                      ))}
                      {(server.allowed_scopes || []).length > 3 && (
                        <span className="text-xs text-text-muted">
                          +{server.allowed_scopes.length - 3} more
                        </span>
                      )}
                      {(server.allowed_scopes || []).length === 0 && (
                        <span className="text-xs text-text-muted">-</span>
                      )}
                    </div>
                  </td>
                  <td className="hidden px-4 py-2.5 text-xs text-text-secondary lg:table-cell">
                    {POLICY_LABELS[server.client_access_policy] ?? server.client_access_policy}
                  </td>
                  <td className="px-4 py-2.5">
                    <Button
                      variant="ghost"
                      size="sm"
                      data-testid={`toggle-resource-server-btn-${server.resource_server_id}`}
                      onClick={() => handleToggle(server)}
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
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="flex gap-2">
                      <IconButton
                        variant="ghost"
                        onClick={() => setFormServer(server)}
                        data-testid={`edit-resource-server-btn-${server.resource_server_id}`}
                        className="hover:bg-transparent hover:text-text-secondary"
                        title="Edit Resource Server"
                        aria-label="Edit Resource Server"
                      >
                        <Edit size={14} />
                      </IconButton>
                      <IconButton
                        variant="danger"
                        onClick={() => setDeleteTarget(server)}
                        data-testid={`delete-resource-server-btn-${server.resource_server_id}`}
                        className="hover:bg-transparent"
                        title="Delete Resource Server"
                        aria-label="Delete Resource Server"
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
        open={!!deleteTarget}
        title="Delete Resource Server"
        message="Deleting is allowed only when no active consents or active grants reference this Resource Server. The canonical URI remains permanently reserved (tombstoned) and can never be reused. Prefer Disable when access still exists."
        confirmLabel="Delete permanently"
        variant="danger"
        onConfirm={handleDelete}
        onCancel={() => setDeleteTarget(null)}
      />

      {formServer && (
        <ResourceServerForm
          server={formServer === 'create' ? null : formServer}
          onClose={() => setFormServer(null)}
          onSaved={refetch}
        />
      )}
    </div>
  )
}
