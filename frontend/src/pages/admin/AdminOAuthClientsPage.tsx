// Per-row actions use the shared IconButton primitive with the house
// convention for icon + hover colour:
//
//   rotate  → RefreshCw 14px, hover text-brand-accent
//   edit    → Pencil    14px, hover text-text-secondary
//   delete  → Trash2    14px, hover text-semantic-error
import { useState } from 'react'
import { Trash2, RefreshCw, Plus, KeyRound, Edit, Eye } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { RotateSecretDialog } from '../../components/admin/RotateSecretDialog'
import { PageHeader } from '../../components/layout/PageHeader'
import { CopyButton } from '../../components/shared/CopyButton'
import { ConsentScreen } from '../../components/oauth/ConsentScreen'
import { TokenClaimsTab } from '../../components/admin/TokenClaimsTab'
import { BrandWordmark } from '../../components/brand/BrandWordmark'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { notify } from '../../stores/toastStore'
import { OAuthClientForm } from './OAuthClientForm'
import { getScopeLabel, type OAuthClient } from './oauthClientConfig'

type FormState = { mode: 'create' } | { mode: 'edit'; client: OAuthClient }

export function AdminOAuthClientsPage() {
  useDocumentTitle('OAuth Clients')
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [formState, setFormState] = useState<FormState | null>(null)
  // Token Claims policy editor modal — opened from the row actions.
  const [claimsClient, setClaimsClient] = useState<{ id: string; name: string } | null>(null)
  const [previewClient, setPreviewClient] = useState<OAuthClient | null>(null)

  // Rotated credentials shown once (the create flow renders its own
  // success screen inside OAuthClientForm).
  const [secretModal, setSecretModal] = useState<string | null>(null)
  const [jwtKeyModal, setJwtKeyModal] = useState<string | null>(null)
  // Rotate actions are destructive (invalidate the live credential)
  // and are gated behind a server-issued safeword; the dialog performs
  // the handshake internally.
  const [rotateTarget, setRotateTarget] = useState<string | null>(null)
  const [rotateJwtKeyTarget, setRotateJwtKeyTarget] = useState<string | null>(null)

  const { data, refetch } = useApiQuery<OAuthClient[]>(queryKeys.oauthClients.list, '/api/oauth-clients')
  const clients: OAuthClient[] = Array.isArray(data) ? data : ((data as { items?: OAuthClient[] } | undefined)?.items as OAuthClient[]) ?? []

  const handleDelete = async () => {
    if (!deleteId) return
    try { await api.delete(`/api/oauth-clients/${deleteId}`); setDeleteId(null); notify.success('Client deleted.'); await refetch() }
    catch (e) { notify.error(e instanceof Error ? e.message : 'Failed') }
  }

  const handleToggle = async (id: string, active: boolean) => {
    try { await api.post(`/api/oauth-clients/${id}/${active ? 'deactivate' : 'activate'}`); await refetch() }
    catch (e) { notify.error(e instanceof Error ? e.message : 'Failed') }
  }

  const clientDisplayName = (c: OAuthClient) => c.client_name || c.name || c.client_id
  const clientGrantTypes = (c: OAuthClient) => c.grant_types || []
  const clientScopes = (c: OAuthClient) => c.scopes || c.allowed_scopes || []

  return (
    <div className="space-y-6">
      <PageHeader
        title="OAuth Clients"
        description={<>Applications that authenticate users through <BrandWordmark />.</>}
        actions={
          <Button icon={<Plus size={16} />} onClick={() => setFormState({ mode: 'create' })} data-testid="create-oauth-client-btn">
            Create Client
          </Button>
        }
      />

      {!clients || clients.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-surface-2 bg-surface-1 py-16 text-center">
          <div className="rounded-2xl bg-surface-2 p-4"><KeyRound className="h-8 w-8 text-text-muted" /></div>
          <h3 className="mt-4 text-lg font-semibold text-text-primary">No OAuth clients yet</h3>
          <p className="mt-2 max-w-sm text-sm text-text-muted">Create your first client to let applications authenticate users.</p>
          <Button className="mt-6" icon={<Plus size={16} />} onClick={() => setFormState({ mode: 'create' })}>
            Create Client
          </Button>
        </div>
      ) : (
        <div className="rounded-2xl border border-surface-2 bg-surface-1 overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-surface-2">
              <tr>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Name</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Client ID</th>
                <th className="hidden md:table-cell px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Redirect URIs</th>
                <th className="hidden md:table-cell px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Grants</th>
                <th className="hidden md:table-cell px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Scopes</th>
                <th className="hidden md:table-cell px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase w-20">Type</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase w-20">Status</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-2">
              {clients.map((c, idx) => (
                <tr key={c.client_id || idx} className="hover:bg-surface-2/50">
                  <td className="px-4 py-2.5 text-sm font-medium text-text-primary">{clientDisplayName(c)}</td>
                  <td className="px-4 py-2.5">
                    <div className="flex items-center gap-2">
                      <code className="text-xs font-mono text-text-secondary">{c.client_id}</code>
                      <CopyButton text={c.client_id} />
                    </div>
                  </td>
                  <td className="hidden md:table-cell px-4 py-2.5">
                    <div className="flex flex-wrap gap-1 max-w-[200px]">
                      {(c.redirect_uris || []).slice(0, 2).map(u => (
                        <span key={u} className="truncate rounded-lg bg-surface-2 px-2 py-0.5 text-xs font-mono text-text-secondary" title={u}>
                          {u.length > 25 ? u.slice(0, 25) + '...' : u}
                        </span>
                      ))}
                      {(c.redirect_uris || []).length > 2 && <span className="text-xs text-text-muted">+{c.redirect_uris.length - 2} more</span>}
                    </div>
                  </td>
                  <td className="hidden md:table-cell px-4 py-2.5"><div className="flex flex-wrap gap-1">{clientGrantTypes(c).map(g => <span key={g} className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary">{g}</span>)}</div></td>
                  <td className="hidden md:table-cell px-4 py-2.5">
                    <div className="flex flex-wrap gap-1">
                      {clientScopes(c).slice(0, 3).map((s: string) => <span key={s} className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary">{s}</span>)}
                      {clientScopes(c).length > 3 && <span className="text-xs text-text-muted">+{clientScopes(c).length - 3} more</span>}
                      {clientScopes(c).length === 0 && <span className="text-xs text-text-muted">-</span>}
                    </div>
                  </td>
                  <td className="hidden md:table-cell px-4 py-2.5"><span className={`inline-flex rounded-lg px-2 py-0.5 text-xs font-medium ${c.is_confidential ? 'bg-brand-wash text-brand-accent' : 'bg-surface-2 text-text-muted'}`}>{c.is_confidential ? 'Confidential' : 'Public'}{c.dpop_bound ? <span className="ml-1 inline-flex rounded-lg bg-semantic-info/10 px-1.5 py-0.5 text-xs font-semibold text-semantic-info" data-testid="dpop-badge">DPoP</span> : null}</span></td>
                  <td className="px-4 py-2.5">
                    <Button variant="ghost" size="sm" onClick={() => handleToggle(c.client_id, c.is_active)} className={`min-h-11 rounded-lg px-3 py-1.5 text-xs font-medium ${c.is_active ? 'bg-semantic-success/10 text-semantic-success hover:bg-semantic-success/20' : 'bg-semantic-error/10 text-semantic-error hover:bg-semantic-error/20'}`} icon={<span className={`h-1.5 w-1.5 rounded-full ${c.is_active ? 'bg-semantic-success' : 'bg-semantic-error'}`} />}>
                      {c.is_active ? 'On' : 'Off'}
                    </Button>
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="flex gap-2">
                      {c.require_consent !== false && (
                        <IconButton variant="ghost" onClick={() => setPreviewClient(c)} className="hover:bg-transparent hover:text-text-secondary" title="Preview consent screen" aria-label="Preview consent screen"><Eye size={14} /></IconButton>
                      )}
                      <IconButton
                        variant="ghost"
                        onClick={() => setClaimsClient({ id: c.client_id, name: clientDisplayName(c) })}
                        data-testid="open-claims-btn"
                        className="hover:bg-transparent hover:text-brand-accent"
                        title="Token Claims (customize JWT claims)"
                        aria-label="Token claims"
                      >
                        <KeyRound size={14} />
                      </IconButton>
                      <IconButton variant="ghost" onClick={() => setFormState({ mode: 'edit', client: c })} className="hover:bg-transparent hover:text-text-secondary" title="Edit client" aria-label="Edit client"><Edit size={14} /></IconButton>
                      <IconButton variant="ghost" onClick={() => setRotateTarget(c.client_id)} data-testid="rotate-secret-btn" className="hover:bg-transparent hover:text-text-secondary" title="Rotate secret" aria-label="Rotate secret"><RefreshCw size={14} /></IconButton>
                      {/* T.2: rotate the JWT key for client_secret_jwt clients. */}
                      {c.token_endpoint_auth_method === 'client_secret_jwt' && c.has_client_secret_jwt_key && (
                        <IconButton
                          variant="ghost"
                          onClick={() => setRotateJwtKeyTarget(c.client_id)}
                          data-testid="rotate-jwt-key-btn"
                          className="hover:bg-transparent hover:text-brand-accent"
                          title="Rotate JWT key"
                          aria-label="Rotate JWT key"
                        >
                          <RefreshCw size={14} />
                        </IconButton>
                      )}
                      <IconButton variant="danger" onClick={() => setDeleteId(c.client_id || idx.toString())} data-testid="delete-client-btn" className="hover:bg-transparent" title="Delete" aria-label="Delete client"><Trash2 size={14} /></IconButton>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmDialog open={!!deleteId} title="Delete OAuth Client" message="All tokens for this client will be revoked. This action cannot be undone." confirmLabel="Delete" variant="danger" onConfirm={handleDelete} onCancel={() => setDeleteId(null)} />

      {/* Rotate secret — destructive, gated by a server-issued safeword.
          The dialog walks the operator through confirm → safeword →
          error/retry; the destructive POST only fires on success. */}
      <RotateSecretDialog
        open={!!rotateTarget}
        targetId={rotateTarget}
        targetLabel={
          data?.find?.((x) => x?.client_id === rotateTarget)?.client_name
        }
        purpose="secret"
        onClose={() => setRotateTarget(null)}
        onSuccess={(newCredential) => {
          if (newCredential) setSecretModal(newCredential)
        }}
        onError={(msg) => notify.error(msg)}
      />

      {/* Rotate JWT key — T.2, same destructive semantics. */}
      <RotateSecretDialog
        open={!!rotateJwtKeyTarget}
        targetId={rotateJwtKeyTarget}
        targetLabel={
          data?.find?.((x) => x?.client_id === rotateJwtKeyTarget)?.client_name
        }
        purpose="jwt_key"
        onClose={() => setRotateJwtKeyTarget(null)}
        onSuccess={(newCredential) => {
          if (newCredential) setJwtKeyModal(newCredential)
        }}
        onError={(msg) => notify.error(msg)}
      />

      {/* Rotated secret modal */}
      {secretModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/50" onClick={() => setSecretModal(null)} />
          <div className="relative z-10 w-full max-w-md sm:max-w-2xl rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent" data-testid="client-created-secret">
            <h3 className="text-lg font-semibold text-text-primary">New Secret</h3>
            <p className="text-xs text-semantic-warning">Copy this secret now. You will not be able to see it again.</p>
            <div className="flex items-center gap-2 rounded-xl border border-surface-2 bg-surface-2 px-4 py-3">
              <code className="flex-1 min-w-0 break-words text-sm font-mono text-text-primary sm:whitespace-nowrap sm:break-normal">{secretModal}</code>
              <CopyButton text={secretModal} label="Copy" className="flex-shrink-0" />
            </div>
            <Button variant="secondary" className="w-full" onClick={() => { setSecretModal(null); setJwtKeyModal(null) }} data-testid="client-created-done">Close</Button>
          </div>
        </div>
      )}

      {/* T.2: standalone modal for ``rotate-jwt-key`` (no client_id
          is shown because the admin is mid-rotation on an existing
          client). */}
      {jwtKeyModal && !secretModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div className="absolute inset-0 bg-black/50" onClick={() => setJwtKeyModal(null)} />
          <div className="relative z-10 w-full max-w-md sm:max-w-2xl rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent" data-testid="client-rotated-jwt-key">
            <h3 className="text-lg font-semibold text-text-primary">New JWT Signing Key</h3>
            <p className="text-xs text-semantic-warning">
              The previous key is now invalid. Copy the new key and hand it to the client operator immediately.
            </p>
            <div className="flex items-center gap-2 rounded-xl border border-surface-2 bg-surface-2 px-4 py-3">
              <code className="flex-1 min-w-0 break-words text-sm font-mono text-text-primary sm:whitespace-nowrap sm:break-normal">{jwtKeyModal}</code>
              <CopyButton text={jwtKeyModal} label="Copy" className="flex-shrink-0" />
            </div>
            <Button variant="secondary" className="w-full" onClick={() => setJwtKeyModal(null)} data-testid="jwt-key-rotated-done">Close</Button>
          </div>
        </div>
      )}

      {/* Preview consent screen modal */}
      {previewClient && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-8">
          <div className="absolute inset-0 bg-black/50" onClick={() => setPreviewClient(null)} />
          <div className="relative z-10 flex w-full max-w-lg flex-col rounded-2xl border border-surface-2 bg-bg-primary shadow-glow-accent max-h-[calc(100vh-4rem)]">
            <div className="flex flex-shrink-0 items-center justify-between border-b border-surface-2 px-6 py-4">
              <h3 className="text-lg font-semibold text-text-primary">Consent Screen Preview</h3>
              <Button variant="ghost" size="sm" onClick={() => setPreviewClient(null)} className="px-3 text-sm hover:bg-surface-2 hover:text-text-secondary">Close</Button>
            </div>
            <div className="flex-1 overflow-y-auto">
              <ConsentScreen
                clientName={previewClient.client_name || previewClient.name || 'Untitled'}
                clientDescription={previewClient.description}
                clientLogoUri={previewClient.logo_uri}
                clientHomepageUri={previewClient.homepage_uri}
                clientTermsUri={previewClient.terms_uri}
                clientPrivacyUri={previewClient.privacy_uri}
                redirectUri={previewClient.redirect_uris?.[0]}
                scopes={(previewClient.allowed_scopes || previewClient.scopes || ['openid', 'profile', 'email']).map(s => ({
                  name: s,
                  description: getScopeLabel(s),
                }))}
                branding={previewClient.branding}
                preview
              />
            </div>
          </div>
        </div>
      )}

      {/* Create / Edit Client Modal */}
      {formState && (
        <OAuthClientForm
          client={formState.mode === 'edit' ? formState.client : null}
          onClose={() => setFormState(null)}
          onSaved={refetch}
        />
      )}

      {/* Token Claims policy editor — opened from the per-row
          KeyRound button. Renders above the OAuth-client form
          (z-50 modal) so the admin can move between editing
          identity and editing claims. */}
      {claimsClient && (
        <TokenClaimsTab
          clientId={claimsClient.id}
          clientName={claimsClient.name}
          onClose={() => setClaimsClient(null)}
        />
      )}
    </div>
  )
}
