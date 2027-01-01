import { useState } from 'react'
import { Globe, Loader2, Trash2 } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { formatDateTime } from '../../lib/utils'
import { ConfirmDialog } from '../shared/ConfirmDialog'
import { notify } from '../../stores/toastStore'

export interface ConnectedConsent {
  consent_id: string
  client_id?: string
  client_name: string
  scopes: string[]
  granted_at: string
  expires_at?: string | null
  revoked: boolean
  revoked_at?: string | null
  resource_server_id?: string | null
  resource_server_name?: string | null
  resource_name?: string | null
  resource_uri?: string | null
}

type ConnectedConsentsResponse =
  | ConnectedConsent[]
  | { items?: ConnectedConsent[]; consents?: ConnectedConsent[] }

function resourceLabel(consent: ConnectedConsent): string {
  return consent.resource_server_name || consent.resource_name || consent.resource_uri || consent.resource_server_id || ''
}

export function ConnectedApps() {
  const [revokeId, setRevokeId] = useState<string | null>(null)
  const [revoking, setRevoking] = useState(false)

  const { data, refetch, isLoading } = useApiQuery<ConnectedConsentsResponse>(
    queryKeys.consents.mine,
    '/api/oauth2/consents',
  )
  const consents: ConnectedConsent[] = Array.isArray(data)
    ? data
    : data?.items || data?.consents || []
  const active = consents.filter((c) => !c.revoked)
  const revoked = consents.filter((c) => c.revoked)

  const handleRevoke = async () => {
    if (!revokeId) return
    setRevoking(true)
    try {
      await api.delete(`/api/oauth2/consents/${revokeId}`)
      setRevokeId(null)
      notify.success('Consent revoked.')
      await refetch()
    } catch (err: unknown) {
      setRevokeId(null)
      notify.error(err instanceof Error ? err.message : 'Failed to revoke consent')
    } finally {
      setRevoking(false)
    }
  }

  return (
    <div className="rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4" data-testid="connected-apps">
      <div>
        <h2 className="text-sm font-semibold text-text-primary flex items-center gap-1.5">
          <Globe size={14} /> Connected Apps
        </h2>
        <p className="mt-1 text-xs text-text-muted">
          Applications and resources you have authorized. Revoking a consent stops refresh and live token checks.
        </p>
      </div>

      {isLoading ? (
        <div className="py-4 text-center">
          <Loader2 className="mx-auto h-5 w-5 animate-spin text-brand-accent" />
        </div>
      ) : active.length === 0 && revoked.length === 0 ? (
        <p className="py-4 text-center text-xs text-text-muted">No connected apps</p>
      ) : (
        <div className="space-y-2">
          {active.map((consent) => (
            <div
              key={consent.consent_id}
              data-testid={`connected-app-${consent.consent_id}`}
              className="flex items-center justify-between gap-3 rounded-xl border border-surface-2 bg-surface-1 px-4 py-3"
            >
              <div className="min-w-0 space-y-0.5">
                <p className="text-sm font-medium text-text-primary truncate">{consent.client_name}</p>
                {consent.resource_server_id || consent.resource_uri ? (
                  <div data-testid={`connected-app-resource-${consent.consent_id}`}>
                    {resourceLabel(consent) && (
                      <p className="text-xs font-medium text-text-secondary truncate">{resourceLabel(consent)}</p>
                    )}
                    {consent.resource_uri && (
                      <p className="text-xs text-text-muted break-all">{consent.resource_uri}</p>
                    )}
                  </div>
                ) : null}
                <p className="text-xs text-text-muted">
                  {consent.scopes.join(', ')} · {formatDateTime(consent.granted_at)}
                </p>
              </div>
              <button
                onClick={() => setRevokeId(consent.consent_id)}
                title="Revoke consent"
                aria-label="Revoke consent"
                className="shrink-0 rounded-lg p-2 text-text-muted transition-colors hover:bg-surface-2 hover:text-semantic-error"
              >
                <Trash2 size={16} aria-hidden="true" />
              </button>
            </div>
          ))}

          {revoked.length > 0 && (
            <div className="space-y-1.5 pt-2">
              <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">Revoked</p>
              {revoked.map((consent) => (
                <div
                  key={consent.consent_id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-surface-2 bg-surface-1 px-4 py-3 opacity-60"
                >
                  <div className="min-w-0 space-y-0.5">
                    <p className="text-sm font-medium text-text-primary truncate">{consent.client_name}</p>
                    {consent.resource_server_id || consent.resource_uri ? (
                      <div>
                        {resourceLabel(consent) && (
                          <p className="text-xs text-text-secondary truncate">{resourceLabel(consent)}</p>
                        )}
                        {consent.resource_uri && (
                          <p className="text-xs text-text-muted break-all">{consent.resource_uri}</p>
                        )}
                      </div>
                    ) : null}
                    <p className="text-xs text-text-muted">
                      Revoked {consent.revoked_at ? formatDateTime(consent.revoked_at) : ''}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={!!revokeId}
        title="Revoke Consent"
        message="The application will need your consent again the next time it connects."
        confirmLabel="Revoke"
        variant="danger"
        loading={revoking}
        onConfirm={handleRevoke}
        onCancel={() => setRevokeId(null)}
      />
    </div>
  )
}

export const ConnectedAppsSection = ConnectedApps
