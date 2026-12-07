import type { Dispatch, SetStateAction } from 'react'
import { Save, X } from 'lucide-react'
import { ScopePicker } from '../../components/shared/ScopePicker'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { formatDateTime } from '../../lib/utils'
import type { EditForm } from './adminApiKeyTypes'

interface ApiKeyEditDialogProps {
  form: EditForm
  onFormChange: Dispatch<SetStateAction<EditForm>>
  neverExpires: boolean
  onNeverExpiresChange: (value: boolean) => void
  currentExpiresAt?: string | null
  saving: boolean
  onSubmit: () => void
  onClose: () => void
}

export function ApiKeyEditDialog({
  form,
  onFormChange,
  neverExpires,
  onNeverExpiresChange,
  currentExpiresAt,
  saving,
  onSubmit,
  onClose,
}: ApiKeyEditDialogProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent" data-testid="key-edit-modal">
        <div className="flex items-center justify-between">
          <h3 className="text-lg font-semibold text-text-primary">Edit API Key</h3>
          <IconButton variant="ghost" onClick={onClose} aria-label="Close" title="Close">
            <X size={16} />
          </IconButton>
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Name</label>
          <input
            value={form.name}
            onChange={(e) => onFormChange({ ...form, name: e.target.value })}
            data-testid="key-edit-name-input"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Description</label>
          <textarea
            value={form.description}
            onChange={(e) => onFormChange({ ...form, description: e.target.value })}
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
            onChange={(value) => onFormChange({ ...form, scopes: value })}
            placeholder="Add custom scope"
            testId="key-edit-scopes"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Allowed IPs (comma-separated, IP or CIDR)</label>
          <input
            value={form.allowed_ips}
            onChange={(e) => onFormChange({ ...form, allowed_ips: e.target.value })}
            placeholder="203.0.113.5, 198.51.100.0/24"
            data-testid="key-edit-allowed-ips-input"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Tier (optional)</label>
          <input
            value={form.tier}
            onChange={(e) => onFormChange({ ...form, tier: e.target.value })}
            placeholder="production, staging, dev"
            data-testid="key-edit-tier-input"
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
            onChange={(e) => onFormChange({ ...form, expires_in_days: e.target.value })}
            disabled={neverExpires}
            placeholder="Expires in days (empty = unchanged)"
            data-testid="key-edit-expires-input"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none btn-cta"
          />
          <label className="mt-1.5 flex cursor-pointer items-center gap-2 text-xs text-text-secondary">
            <input
              type="checkbox"
              checked={neverExpires}
              onChange={(e) => onNeverExpiresChange(e.target.checked)}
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
          <Button variant="secondary" className="flex-1" onClick={onClose}>Cancel</Button>
          <Button
            className="flex-1"
            onClick={onSubmit}
            loading={saving}
            data-testid="key-edit-submit"
            icon={<Save size={16} />}
          >
            Save
          </Button>
        </div>
      </div>
    </div>
  )
}
