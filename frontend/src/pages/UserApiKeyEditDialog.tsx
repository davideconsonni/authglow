import { Loader2, X } from 'lucide-react'
import { ScopePicker } from '../components/shared/ScopePicker'
import { formatDateTime } from '../lib/utils'
import type { EditForm } from './userApiKeyTypes'

interface UserApiKeyEditDialogProps {
  form: EditForm
  setForm: (form: EditForm) => void
  neverExpires: boolean
  setNeverExpires: (value: boolean) => void
  currentExpiresAt: string | null
  saving: boolean
  onSubmit: () => void
  onClose: () => void
}

export function UserApiKeyEditDialog({
  form,
  setForm,
  neverExpires,
  setNeverExpires,
  currentExpiresAt,
  saving,
  onSubmit,
  onClose,
}: UserApiKeyEditDialogProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent" data-testid="key-edit-modal">
        <div className="flex items-center justify-between">
          <h3 className="text-lg font-semibold text-text-primary">Edit API Key</h3>
          <button onClick={onClose} className="text-text-muted hover:text-text-primary" aria-label="Close">
            <X size={16} />
          </button>
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Name</label>
          <input
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            data-testid="key-edit-name-input"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Description</label>
          <textarea
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
            placeholder="e.g. Production server backup automation, rotated 2026-Q3"
            rows={2}
            data-testid="key-edit-description-input"
            className="w-full resize-y rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Scopes</label>
          <ScopePicker
            value={form.scopes}
            onChange={(value) => setForm({ ...form, scopes: value })}
            placeholder="Add custom scope"
            testId="key-edit-scopes"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Allowed IPs (comma-separated, IP or CIDR)</label>
          <input
            value={form.allowed_ips}
            onChange={(e) => setForm({ ...form, allowed_ips: e.target.value })}
            placeholder="203.0.113.5, 198.51.100.0/24"
            data-testid="key-edit-allowed-ips-input"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Expiration</label>
          <input
            type="number"
            min={1}
            max={365}
            value={form.expires_in_days}
            onChange={(e) => setForm({ ...form, expires_in_days: e.target.value })}
            disabled={neverExpires}
            placeholder="Expires in days (empty = unchanged)"
            data-testid="key-edit-expires-input"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none btn-cta"
          />
          <label className="mt-1.5 flex cursor-pointer items-center gap-2 text-xs text-text-secondary">
            <input
              type="checkbox"
              checked={neverExpires}
              onChange={(e) => setNeverExpires(e.target.checked)}
              data-testid="key-edit-never-expires-toggle"
              className="accent-brand-accent"
            />
            Never expires
            {currentExpiresAt ? (
              <span className="text-text-muted">(currently: {formatDateTime(currentExpiresAt)})</span>
            ) : null}
          </label>
        </div>
        <div className="flex gap-3 pt-2">
          <button onClick={onClose} className="flex-1 rounded-xl border border-surface-2 px-4 py-2 text-sm text-text-secondary hover:bg-surface-2 transition-colors">Cancel</button>
          <button
            onClick={onSubmit}
            disabled={saving}
            data-testid="key-edit-submit"
            className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02] btn-cta disabled:hover:scale-100"
          >
            {saving ? <Loader2 size={16} className="animate-spin" /> : null}
            Save
          </button>
        </div>
      </div>
    </div>
  )
}
