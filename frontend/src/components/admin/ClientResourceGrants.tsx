// Read-only summary of the Resource Server grants held by one OAuth client.
// Grant management lives on the Resource Servers page; the client detail
// links there instead of duplicating mutations.

import { useEffect, useState } from 'react'
import { api } from '../../lib/api'
import { ROUTES } from '../../lib/constants'
import type {
  ResourceServer,
  ResourceServerClientGrant,
} from '../../types/resourceServer'

interface ClientResourceGrantsProps {
  clientId: string
}

interface GrantRow {
  server: ResourceServer
  grant: ResourceServerClientGrant
}

export function ClientResourceGrants({ clientId }: ClientResourceGrantsProps) {
  const [rows, setRows] = useState<GrantRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    const load = async () => {
      setLoading(true)
      setError(null)
      try {
        const servers = await api.get<ResourceServer[]>('/api/resource-servers')
        const serverList = Array.isArray(servers) ? servers : []
        const perServer = await Promise.all(
          serverList.map(async (server) => {
            try {
              const grants = await api.get<ResourceServerClientGrant[]>(
                `/api/resource-servers/${encodeURIComponent(server.resource_server_id)}/client-grants?include_revoked=true`,
              )
              const matches = (Array.isArray(grants) ? grants : []).filter(
                (grant) => grant.client_id === clientId,
              )
              return matches.map((grant) => ({ server, grant }))
            } catch {
              return []
            }
          }),
        )
        if (!cancelled) setRows(perServer.flat())
      } catch (caught: unknown) {
        if (!cancelled) {
          setError(caught instanceof Error ? caught.message : 'Failed to load grants')
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    void load()
    return () => {
      cancelled = true
    }
  }, [clientId])

  return (
    <section
      className="mt-4 rounded-xl border border-surface-2 bg-nested-panel p-4 space-y-3"
      data-testid="client-resource-grants"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-text-muted">
          Resource Server grants
        </h4>
        <a
          href={ROUTES.ADMIN.RESOURCE_SERVERS}
          className="text-xs font-medium text-brand-accent hover:underline"
          data-testid="client-grants-manage-link"
        >
          Manage on Resource Servers
        </a>
      </div>

      {loading ? (
        <p className="text-xs text-text-muted">Loading grants…</p>
      ) : error ? (
        <p className="text-xs text-semantic-error" role="alert">
          {error}
        </p>
      ) : rows.length === 0 ? (
        <p className="text-xs text-text-muted" data-testid="client-grants-empty">
          No Resource Server grants for this client.
        </p>
      ) : (
        <ul className="space-y-2">
          {rows.map(({ server, grant }) => (
            <li
              key={`${server.resource_server_id}:${grant.grant_id}`}
              className="rounded-lg border border-surface-2 bg-surface-1 p-3"
              data-testid="client-resource-grant-row"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-medium text-text-primary">{server.name}</p>
                  <code className="text-xs font-mono text-text-muted">{server.resource_uri}</code>
                </div>
                <span
                  className={`inline-flex rounded-lg px-2 py-0.5 text-xs font-medium ${
                    grant.status === 'active'
                      ? 'bg-semantic-success/10 text-semantic-success'
                      : 'bg-semantic-error/10 text-semantic-error'
                  }`}
                >
                  {grant.status}
                </span>
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                {grant.scopes.map((scope) => (
                  <span key={scope} className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary">
                    {scope}
                  </span>
                ))}
              </div>
              <p className="mt-2 text-xs text-text-muted">
                {grant.allow_user_delegation ? 'User delegation' : 'No user delegation'} ·{' '}
                {grant.allow_client_credentials ? 'Client credentials' : 'No client credentials'}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
