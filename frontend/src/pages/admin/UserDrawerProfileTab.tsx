import { Ban, Clock, Plus, RefreshCw, Shield, ShieldOff, X } from 'lucide-react'
import { formatDateTime } from '../../lib/utils'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { TabsContent } from '../../components/ui/tabs'
import { UserRolesSection } from './UserRolesSection'
import type { UserDrawerModel } from './useUserDrawer'
import type { AdminUserDetail } from '../../types/user'

interface UserDrawerProfileTabProps {
  model: UserDrawerModel
  user: AdminUserDetail
  userId: string
  onUserUpdated: () => void
}

export function UserDrawerProfileTab({ model, user, userId, onUserUpdated }: UserDrawerProfileTabProps) {
  const {
    initials, isSuspended, isLocked,
    edit, dispatch, newScope, setNewScope, addScope, removeScope,
    keys, setShowSetPassword, setConfirmAction, setShowSuspend,
  } = model

  return (
              <TabsContent value="profile" className="m-0 focus-visible:outline-none">
                <div className="grid grid-cols-1 gap-6 p-6 lg:grid-cols-[260px_1fr]">
                  {/* Aside — sticky within the scroll container on lg+ */}
                  <aside className="space-y-4 lg:sticky lg:top-0 lg:self-start">
                    <div className="flex flex-col items-center rounded-2xl border border-surface-2 bg-surface-1 p-5 text-center">
                      <span className="inline-flex h-20 w-20 items-center justify-center rounded-full bg-brand-wash text-2xl font-bold text-brand-accent">{initials}</span>
                      <p className="mt-3 text-sm font-semibold text-text-primary">{user.first_name} {user.last_name}</p>
                      <p className="text-xs text-text-muted">{user.email}</p>
                      <div className="mt-3 flex flex-wrap justify-center gap-1.5">
                        <span className={`inline-flex items-center gap-1 rounded-lg px-2 py-0.5 text-[11px] font-medium ${user.is_active ? 'bg-semantic-success/10 text-semantic-success' : 'bg-semantic-error/10 text-semantic-error'}`}>
                          <span className={`h-1.5 w-1.5 rounded-full ${user.is_active ? 'bg-semantic-success' : 'bg-semantic-error'}`} />
                          {user.is_active ? 'Active' : 'Inactive'}
                        </span>
                        {user.mfa_enabled && <span className="inline-flex rounded-lg bg-brand-wash px-2 py-0.5 text-[11px] font-medium text-brand-accent">MFA</span>}
                        {isSuspended && <span className="inline-flex rounded-lg bg-semantic-warning/10 px-2 py-0.5 text-[11px] font-medium text-semantic-warning">Suspended</span>}
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-xs">
                      <div className="rounded-lg bg-surface-1 border border-surface-2 p-2"><p className="text-text-muted">Logins</p><p className="text-text-primary font-medium">{user.login_count ?? 0}</p></div>
                      <div className="rounded-lg bg-surface-1 border border-surface-2 p-2"><p className="text-text-muted">Failed</p><p className="text-text-primary font-medium">{user.failed_login_count ?? 0}</p></div>
                      <div className="rounded-lg bg-surface-1 border border-surface-2 p-2 col-span-2"><p className="text-text-muted">Created</p><p className="text-text-primary font-medium">{user.created_at ? formatDateTime(user.created_at) : '-'}</p></div>
                      <div className="rounded-lg bg-surface-1 border border-surface-2 p-2 col-span-2"><p className="text-text-muted">Last login</p><p className="text-text-primary font-medium">{user.last_login ? formatDateTime(user.last_login) : '-'}</p></div>
                    </div>
                  </aside>

                  {/* Main column */}
                  <div className="space-y-4">
                    <div className="rounded-xl border border-surface-2 bg-surface-1 p-4 space-y-3">
                      <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider">Edit Profile</h3>
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <div><label className="mb-1 block text-xs text-text-muted">First name</label><input value={edit.first} onChange={e => dispatch({ type: 'SET_FIRST', value: e.target.value })} className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-sm text-text-primary focus:border-brand-accent focus:outline-none" /></div>
                        <div><label className="mb-1 block text-xs text-text-muted">Last name</label><input value={edit.last} onChange={e => dispatch({ type: 'SET_LAST', value: e.target.value })} className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-sm text-text-primary focus:border-brand-accent focus:outline-none" /></div>
                      </div>
                      <div><label className="mb-1 block text-xs text-text-muted">Email</label><input value={edit.email} onChange={e => dispatch({ type: 'SET_EMAIL', value: e.target.value })} type="email" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-sm text-text-primary focus:border-brand-accent focus:outline-none" /></div>
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <div><label className="mb-1 block text-xs text-text-muted">Phone</label><input value={edit.phone} onChange={e => dispatch({ type: 'SET_PHONE', value: e.target.value })} placeholder="+1234567890" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-sm text-text-primary focus:border-brand-accent focus:outline-none" /></div>
                        <div><label className="mb-1 block text-xs text-text-muted">Avatar URL</label><input value={edit.avatar_url} onChange={e => dispatch({ type: 'SET_AVATAR', value: e.target.value })} placeholder="https://..." className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-2 text-sm text-text-primary focus:border-brand-accent focus:outline-none" /></div>
                      </div>
                      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={edit.verified} onChange={e => dispatch({ type: 'SET_VERIFIED', value: e.target.checked })} className="rounded border-surface-2 text-brand-accent focus:ring-brand-accent" /><span className="text-text-primary">Email verified</span></label>
                    </div>

                    <div className="rounded-xl border border-surface-2 bg-surface-1 p-4 space-y-3">
                      <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider">Scopes</h3>
                      <div className="flex flex-wrap gap-1.5 min-h-[28px]">
                        {edit.scopes.map(s => (
                          <span key={s} className="inline-flex items-center gap-1 rounded-lg bg-surface-2 px-2 py-0.5 text-[11px] text-text-secondary">
                            {s}
                            <IconButton variant="ghost" size="sm" onClick={() => removeScope(s)} aria-label={`Remove scope ${s}`} className="h-4 w-4 text-text-muted hover:bg-transparent hover:text-semantic-error"><X size={12} /></IconButton>
                          </span>
                        ))}
                        {edit.scopes.length === 0 && <span className="text-[11px] text-text-muted italic">No scopes</span>}
                      </div>
                      <div className="flex gap-2">
                        <input value={newScope} onChange={e => setNewScope(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addScope() } }} placeholder="Add scope..." className="flex-1 rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary focus:border-brand-accent focus:outline-none" />
                        <IconButton variant="ghost" size="sm" onClick={addScope} disabled={!newScope.trim()} aria-label="Add scope" className="bg-brand-wash px-2.5 text-brand-accent hover:bg-brand-wash-faint hover:text-brand-accent"><Plus size={14} /></IconButton>
                      </div>
                    </div>

                    <UserRolesSection userId={userId} onUserUpdated={onUserUpdated} />

                    {!user.is_federated && (
                      <div className="rounded-xl border border-surface-2 bg-surface-1 p-4 space-y-3">
                        <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider">Password &amp; Credentials</h3>
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setShowSetPassword(true)} data-testid="set-password-btn">
                            Set Password
                          </Button>
                          <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setConfirmAction('send-password-reset')} data-testid="send-password-reset-btn">
                            Send Password Reset
                          </Button>
                          {!user.password_expired && (
                            <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setConfirmAction('expire-password')} data-testid="expire-password-btn">
                              Expire Password
                            </Button>
                          )}
                          {isLocked && (
                            <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setConfirmAction('unlock')} data-testid="unlock-account-btn">
                              Unlock Account
                            </Button>
                          )}
                          {user.failed_login_count > 0 && (
                            <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setConfirmAction('reset-failed-attempts')} data-testid="reset-attempts-btn">
                              Reset Failed Attempts
                            </Button>
                          )}
                        </div>
                      </div>
                    )}

                    {!user.is_federated && (
                      <div className="rounded-xl border border-surface-2 bg-surface-1 p-4 space-y-3">
                        <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider">MFA</h3>
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          {user.mfa_enabled && (
                            <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setConfirmAction('disable-mfa')} data-testid="disable-mfa-btn" icon={<Shield size={12} />}>
                              Disable MFA
                            </Button>
                          )}
                          {user.mfa_enabled && (
                            <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setConfirmAction('reset-mfa')} data-testid="reset-mfa-btn" icon={<ShieldOff size={12} />}>
                              Reset MFA
                            </Button>
                          )}
                          {user.mfa_enabled && (
                            <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setConfirmAction('regenerate-backup-codes')} data-testid="regenerate-codes-btn" icon={<RefreshCw size={12} />}>
                              Regenerate Backup Codes
                            </Button>
                          )}
                          {!user.mfa_enabled && (
                            <p className="col-span-full text-xs text-text-muted italic py-1">MFA is not enabled</p>
                          )}
                        </div>
                      </div>
                    )}

                    {user.is_federated && (
                      <div className="rounded-xl border border-surface-2 bg-surface-1 p-4">
                        <p className="text-xs text-text-muted italic">
                          Credentials and MFA for this account are managed by an external identity provider.
                        </p>
                      </div>
                    )}

                    <div className="rounded-xl border border-surface-2 bg-surface-1 p-4 space-y-3">
                      <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider">Account Status</h3>
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        {isSuspended ? (
                          <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setConfirmAction('unsuspend')} data-testid="unsuspend-btn" icon={<Clock size={12} />}>
                            Remove Suspension (until {formatDateTime(user.suspended_until!)})
                          </Button>
                        ) : (
                          <Button variant="secondary" size="sm" className="justify-start text-left font-medium" onClick={() => setShowSuspend(true)} data-testid="suspend-btn" icon={<Ban size={12} />}>
                            Suspend User
                          </Button>
                        )}
                      </div>
                    </div>

                    {keys && keys.length > 0 && (
                      <div className="rounded-xl border border-surface-2 bg-surface-1 p-4 space-y-3">
                        <h3 className="text-xs font-semibold text-text-muted uppercase tracking-wider">API Keys ({keys.length})</h3>
                        <div className="space-y-1.5">
                          {(keys as Array<Record<string, unknown>>).map(k => (
                            <div key={k.key_id as string} className="rounded-lg bg-surface-2 px-3 py-2 text-xs">
                              <span className="text-text-primary font-medium">{k.name as string}</span>
                              <code className="ml-2 text-text-muted">{((k.key_prefix ?? (k.key_id as string)?.slice(0,8)) as string)}...</code>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </TabsContent>
  )
}
