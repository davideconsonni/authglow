import type { Dispatch, SetStateAction } from 'react'
import { Save } from 'lucide-react'
import { Banner } from '../../components/shared/Banner'
import { ScopePicker } from '../../components/shared/ScopePicker'
import { Button } from '../../components/ui/Button'
import type { CreateForm } from './adminApiKeyTypes'

interface ApiKeyCreateDialogProps {
  form: CreateForm
  onFormChange: Dispatch<SetStateAction<CreateForm>>
  error: string | null
  onDismissError: () => void
  saving: boolean
  onSubmit: () => void
  onClose: () => void
}

export function ApiKeyCreateDialog({
  form,
  onFormChange,
  error,
  onDismissError,
  saving,
  onSubmit,
  onClose,
}: ApiKeyCreateDialogProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
        <h3 className="text-lg font-semibold text-text-primary">Create API Key</h3>

        {error && (
          <Banner
            variant="error"
            size="sm"
            onDismiss={onDismissError}
            data-testid="apikey-form-error"
          >
            {error}
          </Banner>
        )}

        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">User email</label>
          <input
            value={form.user_email}
            onChange={(e) => onFormChange({ ...form, user_email: e.target.value })}
            placeholder="user@example.com"
            type="email"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Key name</label>
          <input
            value={form.name}
            onChange={(e) => onFormChange({ ...form, name: e.target.value })}
            placeholder="Production API key"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Scopes</label>
          <ScopePicker
            value={form.scopes}
            onChange={(value) => onFormChange({ ...form, scopes: value })}
            placeholder="Add custom scope"
            testId="key-scopes"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Description (optional)</label>
          <textarea
            value={form.description}
            onChange={(e) => onFormChange({ ...form, description: e.target.value })}
            placeholder="e.g. Production server backup automation, rotated 2026-Q3"
            rows={2}
            data-testid="key-description-input"
            className="w-full resize-y rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Expiration (days, optional)</label>
          <input
            value={form.expires_in_days}
            onChange={(e) => onFormChange({ ...form, expires_in_days: e.target.value })}
            placeholder="365"
            type="number"
            min="1"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Restrict to IPs or CIDR ranges (comma-separated, optional)</label>
          <input
            value={form.allowed_ips}
            onChange={(e) => onFormChange({ ...form, allowed_ips: e.target.value })}
            placeholder="203.0.113.5, 198.51.100.0/24"
            data-testid="key-allowed-ips-input"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-text-muted">Tier (optional)</label>
          <input
            value={form.tier}
            onChange={(e) => onFormChange({ ...form, tier: e.target.value })}
            placeholder="production, staging, dev"
            data-testid="key-tier-input"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
        </div>

        <div className="flex gap-3 pt-2">
          <Button variant="secondary" className="flex-1" onClick={onClose}>
            Cancel
          </Button>
          <Button
            className="flex-1"
            onClick={onSubmit}
            disabled={!form.name || !form.user_email}
            loading={saving}
            icon={<Save size={16} />}
          >
            Create Key
          </Button>
        </div>
      </div>
    </div>
  )
}
