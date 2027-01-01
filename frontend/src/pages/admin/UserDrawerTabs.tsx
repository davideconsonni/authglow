// Read-only tab bodies for the admin user detail drawer.
//
// They receive already-fetched data plus the few callbacks they need,
// which keeps UserDrawer focused on fetching, mutations and modal
// orchestration.

import { useState } from 'react'
import {
  AlertTriangle, Fingerprint, Globe, History, KeyRound, Loader2,
  LogOut, Monitor, Smartphone, Trash2,
} from 'lucide-react'
import { api } from '../../lib/api'
import { formatDateTime } from '../../lib/utils'
import { notify } from '../../stores/toastStore'

export interface SessionItem {
  id: string; client_id: string; scopes: string[]
  created_at: string; expires_at: string | null; last_used_at: string | null; ip_address: string | null
}

export interface PasskeyItem {
  credential_id: string; name: string; device_type: string | null
  transports: string[]; created_at: string; last_used_at: string | null
}

export interface LoginHistoryItem {
  id: string; success: boolean; ip_address: string | null
  user_agent: string | null; failure_reason: string | null; timestamp: string
}

export interface SecurityEventItem {
  id: string; event_type: string; description: string | null
  ip_address: string | null; timestamp: string
}

export interface AdminActionItem {
  id: string; action_type: string; admin_email: string
  target_user_email: string | null; details: Record<string, unknown> | null
  ip_address: string | null; timestamp: string
}

export interface OAuthConsentItem {
  consent_id: string; client_id: string; client_name: string
  scopes: string[]; granted_at: string; expires_at: string | null
  revoked: boolean; revoked_at: string | null
  resource_server_id?: string | null
  resource_server_name?: string | null
  resource_name?: string | null
  resource_uri?: string | null
}

interface SessionsTabProps {
  sessions: { items: SessionItem[]; total: number } | undefined
  onRevokeSession: (sessionId: string) => void
  onRevokeAll: () => void
}

export function SessionsTab({ sessions, onRevokeSession, onRevokeAll }: SessionsTabProps) {
  return (
    <div className="p-6 space-y-4">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider">Active Sessions</h3>
        {(sessions?.items ?? []).length > 0 && (
          <button onClick={onRevokeAll} data-testid="revoke-all-sessions-btn" className="flex items-center gap-1 rounded-lg bg-semantic-error/10 px-2 py-1 text-xs font-medium text-semantic-error hover:bg-semantic-error/20">
            <LogOut size={12} />Revoke All
          </button>
        )}
      </div>
      {!sessions ? (
        <div className="py-4 text-center"><Loader2 className="mx-auto h-4 w-4 animate-spin text-brand-accent" /></div>
      ) : sessions.items.length === 0 ? (
        <p className="text-xs text-text-muted italic py-2">No active sessions</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-surface-2">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-surface-2 bg-surface-2/50">
                <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Client</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Created</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Last Used</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">IP</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-2">
              {sessions.items.map(s => (
                <tr key={s.id} className="hover:bg-surface-2/30">
                  <td className="px-3 py-2 text-text-primary font-medium">{s.client_id}</td>
                  <td className="px-3 py-2 text-text-muted">{formatDateTime(s.created_at)}</td>
                  <td className="px-3 py-2 text-text-muted">{s.last_used_at ? formatDateTime(s.last_used_at) : '-'}</td>
                  <td className="px-3 py-2 text-text-muted font-mono">{s.ip_address ?? '-'}</td>
                  <td className="px-3 py-2 text-right">
                    <button onClick={() => onRevokeSession(s.id)} data-testid={`revoke-session-${s.id}`} className="rounded p-1 text-text-muted hover:text-semantic-error" title="Revoke session">
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

interface PasskeysTabProps {
  passkeys: PasskeyItem[] | undefined
  onDeletePasskey: (credentialId: string) => void
}

export function PasskeysTab({ passkeys, onDeletePasskey }: PasskeysTabProps) {
  return (
    <div className="p-6 space-y-3">
      <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider">Passkeys {passkeys ? `(${passkeys.length})` : ''}</h3>
      {!passkeys ? (
        <div className="py-4 text-center"><Loader2 className="mx-auto h-4 w-4 animate-spin text-brand-accent" /></div>
      ) : passkeys.length === 0 ? (
        <div className="flex flex-col items-center py-8 text-center rounded-xl border border-surface-2 bg-surface-1">
          <Fingerprint size={32} className="text-text-muted mb-2 opacity-40" />
          <p className="text-sm text-text-muted italic">No passkeys registered</p>
        </div>
      ) : (
        <div className="space-y-1.5">
          {passkeys.map(pk => (
            <div key={pk.credential_id} className="flex items-center justify-between rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-sm">
              <div className="flex items-center gap-3 min-w-0">
                {pk.device_type === 'phone' ? <Smartphone size={16} className="shrink-0 text-text-muted" />
                  : pk.device_type === 'computer' ? <Monitor size={16} className="shrink-0 text-text-muted" />
                  : <KeyRound size={16} className="shrink-0 text-text-muted" />}
                <div className="min-w-0">
                  <p className="text-text-primary truncate font-medium">{pk.name}</p>
                  <p className="text-xs text-text-muted">
                    {formatDateTime(pk.created_at)}
                    {pk.last_used_at ? ` · Last used ${formatDateTime(pk.last_used_at)}` : ''}
                    {pk.transports?.length ? ` · ${pk.transports.join(', ')}` : ''}
                  </p>
                </div>
              </div>
              <button onClick={() => onDeletePasskey(pk.credential_id)} data-testid={`delete-passkey-${pk.credential_id}`} className="shrink-0 rounded p-1 text-text-muted hover:text-semantic-error ml-2" title="Delete passkey">
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

interface LoginHistoryTabProps {
  history: { items: LoginHistoryItem[]; total: number } | undefined
}

export function LoginHistoryTab({ history }: LoginHistoryTabProps) {
  return (
    <div className="p-6 space-y-3">
      <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider flex items-center gap-1.5">
        <History size={12} />Login History {history ? `(${history.total})` : ''}
      </h3>
      {!history ? (
        <div className="py-3 text-center"><Loader2 className="mx-auto h-4 w-4 animate-spin text-brand-accent" /></div>
      ) : history.items.length === 0 ? (
        <p className="text-xs text-text-muted italic py-2">No login history</p>
      ) : (
        <div className="overflow-x-auto max-h-96 overflow-y-auto rounded-lg border border-surface-2">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-surface-1"><tr className="border-b border-surface-2">
              <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Status</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Time</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">IP</th>
            </tr></thead>
            <tbody className="divide-y divide-surface-2">
              {history.items.slice(0, 20).map(h => (
                <tr key={h.id} className="hover:bg-surface-2/30">
                  <td className="px-3 py-2">
                    <span className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium ${h.success ? 'bg-semantic-success/10 text-semantic-success' : 'bg-semantic-error/10 text-semantic-error'}`}>
                      {h.success ? 'OK' : 'FAIL'}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-text-muted whitespace-nowrap">{formatDateTime(h.timestamp)}</td>
                  <td className="px-3 py-2 text-text-muted font-mono">{h.ip_address ?? '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

interface SecurityEventsTabProps {
  events: { items: SecurityEventItem[]; total: number } | undefined
}

export function SecurityEventsTab({ events }: SecurityEventsTabProps) {
  return (
    <div className="p-6 space-y-3">
      <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider flex items-center gap-1.5">
        <AlertTriangle size={12} />Security Events {events ? `(${events.total})` : ''}
      </h3>
      {!events ? (
        <div className="py-3 text-center"><Loader2 className="mx-auto h-4 w-4 animate-spin text-brand-accent" /></div>
      ) : events.items.length === 0 ? (
        <p className="text-xs text-text-muted italic py-2">No security events</p>
      ) : (
        <div className="overflow-x-auto max-h-96 overflow-y-auto rounded-lg border border-surface-2">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-surface-1"><tr className="border-b border-surface-2">
              <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Event</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Time</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Description</th>
            </tr></thead>
            <tbody className="divide-y divide-surface-2">
              {events.items.slice(0, 20).map(e => (
                <tr key={e.id} className="hover:bg-surface-2/30">
                  <td className="px-3 py-2">
                    <span className="rounded bg-brand-wash px-1.5 py-0.5 font-mono text-xs text-brand-accent">
                      {e.event_type.replace(/_/g, ' ')}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-text-muted whitespace-nowrap">{formatDateTime(e.timestamp)}</td>
                  <td className="px-3 py-2 text-text-muted truncate max-w-[280px]">{e.description ?? '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

interface ConnectedAppsTabProps {
  consents: OAuthConsentItem[] | undefined
  onRevoke?: (consentId: string) => void
}

function consentResourceLabel(consent: OAuthConsentItem): string {
  return consent.resource_server_name || consent.resource_name || consent.resource_uri || consent.resource_server_id || ''
}

export function ConnectedAppsTab({ consents, onRevoke }: ConnectedAppsTabProps) {
  const [localRevoked, setLocalRevoked] = useState<Set<string>>(new Set())
  const [revokingId, setRevokingId] = useState<string | null>(null)

  const handleRevoke = async (consentId: string) => {
    if (onRevoke) {
      onRevoke(consentId)
      return
    }
    setRevokingId(consentId)
    try {
      await api.post(`/api/admin/oauth-consents/${consentId}/revoke`)
      setLocalRevoked(prev => new Set(prev).add(consentId))
      notify.success('Consent revoked.')
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to revoke consent')
    } finally {
      setRevokingId(null)
    }
  }

  return (
    <div className="p-6 space-y-3">
      <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider flex items-center gap-1.5">
        <Globe size={12} />Connected Apps {consents ? `(${consents.length})` : ''}
      </h3>
      {!consents ? (
        <div className="py-3 text-center"><Loader2 className="mx-auto h-4 w-4 animate-spin text-brand-accent" /></div>
      ) : consents.length === 0 ? (
        <p className="text-xs text-text-muted italic py-2">No connected apps</p>
      ) : (
        <div className="space-y-1.5">
          {consents.filter(c => !c.revoked && !localRevoked.has(c.consent_id)).map(c => (
            <div key={c.consent_id} data-testid={`connected-app-row-${c.consent_id}`} className="flex items-center justify-between rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-sm">
              <div className="min-w-0">
                <p className="text-text-primary font-medium">{c.client_name}</p>
                {(c.resource_server_id || c.resource_uri) && (
                  <div data-testid={`connected-app-resource-${c.consent_id}`}>
                    {consentResourceLabel(c) && (
                      <p className="text-xs text-text-secondary font-medium">{consentResourceLabel(c)}</p>
                    )}
                    {c.resource_uri && <p className="text-xs text-text-muted break-all">{c.resource_uri}</p>}
                  </div>
                )}
                <p className="text-xs text-text-muted">
                  {c.scopes.join(', ')} · {formatDateTime(c.granted_at)}
                </p>
              </div>
              <button
                onClick={() => void handleRevoke(c.consent_id)}
                disabled={revokingId === c.consent_id}
                className="shrink-0 rounded p-1 text-text-muted hover:text-semantic-error ml-2 disabled:opacity-50"
                title="Revoke consent"
                aria-label="Revoke consent"
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
          {consents.filter(c => c.revoked || localRevoked.has(c.consent_id)).length > 0 && (
            <>
              <p className="text-xs text-text-muted pt-2 pb-1 uppercase tracking-wider">Revoked</p>
              {consents.filter(c => c.revoked || localRevoked.has(c.consent_id)).map(c => (
                <div key={c.consent_id} className="flex items-center justify-between rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-sm opacity-60">
                  <div className="min-w-0">
                    <p className="text-text-primary font-medium">{c.client_name}</p>
                    {(c.resource_server_id || c.resource_uri) && (
                      <div>
                        {consentResourceLabel(c) && (
                          <p className="text-xs text-text-secondary">{consentResourceLabel(c)}</p>
                        )}
                        {c.resource_uri && <p className="text-xs text-text-muted break-all">{c.resource_uri}</p>}
                      </div>
                    )}
                    <p className="text-xs text-text-muted">Revoked {c.revoked_at ? formatDateTime(c.revoked_at) : ''}</p>
                  </div>
                </div>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  )
}

interface AdminLogTabProps {
  actions: { items: AdminActionItem[]; total: number } | undefined
}

export function AdminLogTab({ actions }: AdminLogTabProps) {
  return (
    <div className="p-6 space-y-3">
      <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider flex items-center gap-1.5">
        <History size={12} />Admin Actions {actions ? `(${actions.total})` : ''}
      </h3>
      {!actions ? (
        <div className="py-3 text-center"><Loader2 className="mx-auto h-4 w-4 animate-spin text-brand-accent" /></div>
      ) : actions.items.length === 0 ? (
        <p className="text-xs text-text-muted italic py-2">No admin actions</p>
      ) : (
        <div className="overflow-x-auto max-h-96 overflow-y-auto rounded-lg border border-surface-2">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-surface-1"><tr className="border-b border-surface-2">
              <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Action</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Admin</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-text-muted">Time</th>
            </tr></thead>
            <tbody className="divide-y divide-surface-2">
              {actions.items.slice(0, 20).map(a => (
                <tr key={a.id} className="hover:bg-surface-2/30">
                  <td className="px-3 py-2">
                    <span className="rounded bg-brand-wash px-1.5 py-0.5 font-mono text-xs text-brand-accent">
                      {a.action_type.replace(/_/g, ' ')}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-text-muted">{a.admin_email}</td>
                  <td className="px-3 py-2 text-text-muted whitespace-nowrap">{formatDateTime(a.timestamp)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
