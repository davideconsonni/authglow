import { useState } from 'react'
import { Ban, Loader2, Search, CheckCircle } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { PageHeader } from '../../components/layout/PageHeader'
import { formatDateTime } from '../../lib/utils'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { notify } from '../../stores/toastStore'

interface ConsentData {
  consent_id: string
  user_email: string
  client_name: string
  scopes: string[]
  granted_at: string
  revoked: boolean
  revoked_at: string | null
  resource_server_id?: string | null
  resource_server_name?: string | null
  resource_name?: string | null
  resource_uri?: string | null
}

function resourceLabel(consent: ConsentData): string {
  return consent.resource_server_name || consent.resource_name || consent.resource_uri || consent.resource_server_id || ''
}

export function AdminConsentsPage() {
  useDocumentTitle('Consents')
  const [revokeId, setRevokeId] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [resourceFilter, setResourceFilter] = useState('')

  const params = new URLSearchParams()
  if (search) params.set('email', search)
  if (resourceFilter) params.set('resource', resourceFilter)
  const queryParam = params.toString() ? `?${params.toString()}` : ''
  const { data, refetch, isLoading } = useApiQuery<ConsentData[] | { items?: ConsentData[]; consents?: ConsentData[] }>(
    queryKeys.admin.consents(search, resourceFilter),
    `/api/admin/oauth-consents${queryParam}`,
  )
  const consents: ConsentData[] = Array.isArray(data) ? data : (data?.items || data?.consents || [])

  const handleRevoke = async () => {
    if (!revokeId) return
    try { await api.post(`/api/admin/oauth-consents/${revokeId}/revoke`); setRevokeId(null); notify.success('Consent revoked.'); await refetch() }
    catch (e) { notify.error(e instanceof Error ? e.message : 'Failed') }
  }

  return (
    <div>
      <PageHeader
        title="OAuth Consents"
        description="When a user authorizes a third-party application via OAuth2, a consent record is created here. You can revoke consents to force users to re-authorize."
      />


      <div className="mb-4 flex flex-wrap gap-3">
        <div className="relative max-w-sm flex-1 min-w-[240px]">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-text-muted" />
          <input
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Filter by user email..."
            aria-label="Filter consents by user email"
            className="w-full rounded-xl border border-border-control bg-surface-1 py-2.5 pl-10 pr-4 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent"
          />
        </div>
        <div className="relative max-w-sm flex-1 min-w-[240px]">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-text-muted" />
          <input
            value={resourceFilter}
            onChange={e => setResourceFilter(e.target.value)}
            placeholder="Filter by resource server..."
            aria-label="Filter consents by resource server"
            className="w-full rounded-xl border border-border-control bg-surface-1 py-2.5 pl-10 pr-4 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent"
          />
        </div>
      </div>

      {isLoading ? (
        <div className="py-8 text-center"><Loader2 className="mx-auto h-6 w-6 animate-spin text-brand-accent" /></div>
      ) : consents.length === 0 ? (
        <div className="rounded-2xl border border-surface-2 bg-surface-1 p-12 text-center">
          <CheckCircle className="mx-auto h-8 w-8 text-text-muted" />
          <h3 className="mt-3 text-sm font-semibold text-text-primary">No consents</h3>
          <p className="mt-1 text-xs text-text-muted">
            {search ? 'No consents match your filter.' : 'User consent grants will appear here when they authorize OAuth2 applications.'}
          </p>
        </div>
      ) : (
        <div className="rounded-2xl border border-surface-2 bg-surface-1 overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-surface-2">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">User</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Client</th>
                <th className="hidden lg:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Resource Server</th>
                <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Scopes</th>
                <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Created</th>
                <th className="px-6 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-2">
              {consents.map((c) => (
                <tr key={c.consent_id} className={`hover:bg-surface-2/50 ${c.revoked ? 'opacity-50' : ''}`}>
                  <td className="px-6 py-3 text-sm text-text-primary">{c.user_email}</td>
                  <td className="px-6 py-3 text-sm text-text-secondary">{c.client_name}</td>
                  <td className="hidden lg:table-cell px-6 py-3 text-sm text-text-secondary">
                    {c.resource_server_id || c.resource_uri ? (
                      <div className="min-w-0">
                        {resourceLabel(c) && (
                          <p className="font-medium text-text-primary truncate">{resourceLabel(c)}</p>
                        )}
                        {c.resource_uri && (
                          <p className="text-xs text-text-muted break-all">{c.resource_uri}</p>
                        )}
                      </div>
                    ) : (
                      <span className="text-text-muted">—</span>
                    )}
                  </td>
                  <td className="hidden md:table-cell px-6 py-3">
                    <div className="flex flex-wrap gap-1">
                      {c.scopes?.map((s) => (
                        <span key={s} className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary">{s}</span>
                      ))}
                    </div>
                  </td>
                  <td className="hidden md:table-cell px-6 py-3 text-sm text-text-muted">{formatDateTime(c.granted_at)}</td>
                  <td className="px-6 py-3">
                    {!c.revoked && (
                      <button onClick={() => setRevokeId(c.consent_id)} className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg text-text-muted transition-colors hover:bg-surface-2 hover:text-semantic-error" title="Revoke consent" aria-label="Revoke consent">
                        <Ban size={16} aria-hidden="true" />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmDialog open={!!revokeId} title="Revoke Consent" message="The user will need to re-authorize on next login." confirmLabel="Revoke" variant="danger" onConfirm={handleRevoke} onCancel={() => setRevokeId(null)} />
    </div>
  )
}
