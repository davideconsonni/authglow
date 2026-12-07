import { Check, Copy, Loader2 } from 'lucide-react'
import { ScopePicker } from '../components/shared/ScopePicker'
import type { CreatedKey } from './userApiKeyTypes'

interface UserApiKeyCreateDialogProps {
  newName: string
  setNewName: (v: string) => void
  newDescription: string
  setNewDescription: (v: string) => void
  newScopes: string
  setNewScopes: (v: string) => void
  newExpires: string
  setNewExpires: (v: string) => void
  newAllowedIps: string
  setNewAllowedIps: (v: string) => void
  newKey: string | null
  createdKeyInfo: CreatedKey | null
  copied: boolean
  onCopy: () => void
  creating: boolean
  onCreate: () => void
  onClose: () => void
}

export function UserApiKeyCreateDialog({
  newName, setNewName,
  newDescription, setNewDescription,
  newScopes, setNewScopes,
  newExpires, setNewExpires,
  newAllowedIps, setNewAllowedIps,
  newKey, createdKeyInfo, copied, onCopy,
  creating, onCreate, onClose,
}: UserApiKeyCreateDialogProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
        {newKey ? (
          <div className="space-y-4 text-center" data-testid="key-created-display">
            <h3 className="text-lg font-semibold text-text-primary">API Key Created</h3>
            <p className="text-xs text-semantic-warning">Copy this key now. It will not be shown again.</p>
            <div className="flex items-center gap-2 rounded-xl bg-surface-2 p-3">
              <code className="flex-1 break-all text-xs text-text-secondary">{newKey}</code>
              <button onClick={onCopy} className="text-text-muted hover:text-text-secondary">
                {copied ? <Check size={16} className="text-semantic-success" /> : <Copy size={16} />}
              </button>
            </div>
            {createdKeyInfo && createdKeyInfo.filtered_scopes.length > 0 && (
              <div
                role="alert"
                data-testid="scope-filter-warning"
                className="rounded-xl border border-semantic-warning/30 bg-semantic-warning/10 p-3 text-left"
              >
                <p className="text-xs font-medium text-semantic-warning">Some scopes were filtered</p>
                <p className="mt-1 text-xs text-text-secondary">
                  Requested: <code className="font-mono">{createdKeyInfo.requested_scopes.join(', ') || '(none)'}</code>
                </p>
                <p className="text-xs text-text-secondary">
                  Granted: <code className="font-mono">{createdKeyInfo.granted_scopes.join(', ') || '(none)'}</code>
                </p>
                <p className="text-xs text-text-secondary">
                  Filtered: <code className="font-mono">{createdKeyInfo.filtered_scopes.join(', ')}</code>
                </p>
                <p className="mt-1 text-[11px] text-text-muted">
                  These scopes were not granted because they are not available on your account.
                </p>
              </div>
            )}
            <button onClick={onClose} data-testid="key-created-done" className="rounded-xl bg-gradient-cta px-6 py-2 text-sm font-semibold text-white">
              Done
            </button>
          </div>
        ) : (
          <div className="space-y-4" data-testid="create-key-modal">
            <h3 className="text-lg font-semibold text-text-primary">Create API Key</h3>
            <input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Key name" data-testid="key-name-input" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            <textarea
              value={newDescription}
              onChange={(e) => setNewDescription(e.target.value)}
              placeholder="Description (optional) — e.g. Production server backup automation, rotated 2026-Q3"
              rows={2}
              data-testid="key-description-input"
              className="w-full resize-y rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20"
            />
            <div>
              <label className="mb-1 block text-xs font-medium text-text-muted">Scopes</label>
              <ScopePicker
                value={newScopes}
                onChange={setNewScopes}
                placeholder="Add custom scope"
                testId="key-scopes"
              />
            </div>
            <input type="number" value={newExpires} onChange={(e) => setNewExpires(e.target.value)} placeholder="Expires in days (optional)" className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            <input
              value={newAllowedIps}
              onChange={(e) => setNewAllowedIps(e.target.value)}
              placeholder="Restrict to IPs or CIDR ranges (comma-separated, optional)"
              data-testid="key-allowed-ips-input"
              className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
            />
            <div className="flex gap-3">
              <button onClick={onClose} className="flex-1 rounded-xl border border-surface-2 px-4 py-2 text-sm text-text-secondary hover:bg-surface-2 transition-colors">Cancel</button>
              <button onClick={onCreate} disabled={creating} data-testid="key-create-submit" className="btn-cta flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white">
                {creating ? <Loader2 size={16} className="animate-spin" /> : null}
                Create
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
