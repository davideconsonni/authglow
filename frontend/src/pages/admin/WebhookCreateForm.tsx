import { Plus } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { WEBHOOK_EVENT_TYPES } from './webhookTypes'

interface WebhookCreateFormProps {
  createUrl: string
  setCreateUrl: (v: string) => void
  createInsecure: boolean
  setCreateInsecure: (v: boolean) => void
  createEvents: string[]
  toggleEvent: (event: string) => void
  urlError: string | null
  urlTouched: boolean
  setUrlTouched: (v: boolean) => void
  formError: string | null
  setFormError: (v: string | null) => void
  editingId: string | null
  creating: boolean
  onCreate: () => void
  onClose: () => void
}

export function WebhookCreateForm({
  createUrl, setCreateUrl,
  createInsecure, setCreateInsecure,
  createEvents, toggleEvent,
  urlError, urlTouched, setUrlTouched,
  formError, setFormError,
  editingId, creating,
  onCreate, onClose,
}: WebhookCreateFormProps) {
  return (
    <div className="mb-6 rounded-2xl border border-surface-2 bg-surface-1 p-5 space-y-4" data-testid="webhooks-create-form">
      <div className="space-y-2">
        <label htmlFor="wh-url" className="block text-xs font-medium text-text-secondary">
          Endpoint URL <span className="text-text-muted">(HTTPS; HTTP only with the insecure flag)</span>
        </label>
        <input
          id="wh-url"
          type="url"
          value={createUrl}
          onChange={(e) => {
            setCreateUrl(e.target.value)
            setUrlTouched(true)
            setFormError(null)
          }}
          placeholder="https://mio-sito.it/hooks/authglow"
          className="w-full rounded-xl border border-surface-2 bg-surface-1 px-3 py-2 text-sm font-mono text-text-primary focus:border-brand-accent focus:outline-none"
        />
        {formError && (
          <p role="alert" data-testid="webhooks-form-error" className="text-xs text-semantic-error">
            {formError}
          </p>
        )}
        {!formError && urlError && urlTouched && (
          <p role="alert" data-testid="webhooks-form-error" className="text-xs text-semantic-error">
            {urlError}
          </p>
        )}
        <label className="flex cursor-pointer items-center gap-2 pt-1 text-xs text-text-secondary">
          <input
            type="checkbox"
            checked={createInsecure}
            onChange={(e) => {
              setCreateInsecure(e.target.checked)
              setFormError(null)
            }}
            data-testid="webhooks-insecure-toggle"
            className="accent-brand-accent"
          />
          Allow insecure HTTP <span className="text-text-muted">(extreme cases only: internal receivers without TLS)</span>
        </label>
        {createInsecure && (
          <p className="text-[11px] text-semantic-warning">
            Warning: events will be delivered in plaintext and the SSRF guard will be disabled for this endpoint.
          </p>
        )}
      </div>
      <div className="space-y-2">
        <p className="text-xs font-medium text-text-secondary">Events</p>
        <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
          {WEBHOOK_EVENT_TYPES.map((t) => (
            <label key={t} className="flex cursor-pointer items-center gap-2 rounded-lg border border-surface-2 bg-surface-1 px-2.5 py-1.5 text-[11px] text-text-secondary hover:border-brand-accent/40">
              <input
                type="checkbox"
                checked={createEvents.includes(t)}
                onChange={() => toggleEvent(t)}
                className="accent-brand-accent"
              />
              <code>{t}</code>
            </label>
          ))}
        </div>
      </div>
      <div className="flex gap-2">
        <Button
          onClick={onCreate}
          disabled={!!urlError || createEvents.length === 0}
          loading={creating}
          data-testid="webhooks-create-confirm"
          icon={<Plus size={14} />}
        >
          {editingId ? 'Save changes' : 'Create webhook'}
        </Button>
        <Button variant="ghost" size="sm" className="px-3 text-xs hover:bg-transparent hover:text-text-secondary" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </div>
  )
}
