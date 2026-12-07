import { Pencil, RotateCcw, ScrollText, Trash2, Webhook as WebhookIcon } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import { formatDateTime } from '../../lib/utils'
import { DeliveriesPanel } from './DeliveriesPanel'
import type { WebhookEndpointRow } from './webhookTypes'

interface WebhookListProps {
  webhooks: WebhookEndpointRow[]
  testingId: string | null
  logOpenId: string | null
  setLogOpenId: (id: string | null) => void
  onTest: (id: string) => void
  onEdit: (webhook: WebhookEndpointRow) => void
  onRotate: (id: string) => void
  onToggleActive: (webhook: WebhookEndpointRow) => void
  onDelete: (id: string) => void
}

export function WebhookList({
  webhooks,
  testingId,
  logOpenId,
  setLogOpenId,
  onTest,
  onEdit,
  onRotate,
  onToggleActive,
  onDelete,
}: WebhookListProps) {
  return (
    <div className="space-y-3">
      {webhooks.map((wh) => (
        <div key={wh.id} className="rounded-2xl border border-surface-2 bg-surface-1">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-4">
            <span
              className={`inline-flex rounded-lg px-2 py-0.5 text-xs font-medium ${
                wh.active
                  ? 'bg-semantic-success/10 text-semantic-success'
                  : 'bg-surface-2 text-text-muted'
              }`}
            >
              {wh.active ? 'active' : 'disabled'}
            </span>
            {wh.insecure && (
              <span
                data-testid={`webhook-insecure-${wh.id}`}
                title="Insecure HTTP endpoint: plaintext deliveries, SSRF guard disabled"
                className="inline-flex rounded-lg bg-semantic-warning/10 px-2 py-0.5 text-xs font-medium text-semantic-warning"
              >
                HTTP
              </span>
            )}
            <div className="min-w-0 flex-1">
              <p className="truncate font-mono text-xs text-text-primary">{wh.url}</p>
              <p className="mt-0.5 flex flex-wrap gap-1">
                {wh.events.map((e) => (
                  <span key={e} className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[9px] text-text-secondary">{e}</span>
                ))}
              </p>
              <p className="mt-1 font-mono text-[10px] text-text-muted">
                {wh.id} · secret {wh.masked_secret} · creato {formatDateTime(wh.created_at)}
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => onTest(wh.id)}
                loading={testingId === wh.id}
                title="Send test event"
                aria-label="Send test event"
                data-testid={`webhook-test-${wh.id}`}
                className="rounded-lg hover:bg-brand-wash-faint hover:text-brand-accent"
                icon={<WebhookIcon size={14} />}
              />
              <IconButton
                variant="ghost"
                onClick={() => onEdit(wh)}
                title="Edit URL & events"
                aria-label={`Edit webhook ${wh.id}`}
                data-testid={`webhook-edit-${wh.id}`}
                className="hover:bg-transparent hover:text-brand-accent"
              >
                <Pencil size={14} />
              </IconButton>
              <IconButton
                variant="ghost"
                onClick={() => setLogOpenId(logOpenId === wh.id ? null : wh.id)}
                title="Delivery log"
                aria-label="Delivery log"
                className={logOpenId === wh.id ? 'text-brand-accent hover:bg-transparent' : 'hover:bg-transparent hover:text-text-secondary'}
              >
                <ScrollText size={14} />
              </IconButton>
              <IconButton
                variant="ghost"
                onClick={() => onRotate(wh.id)}
                title="Rotate signing secret"
                aria-label="Rotate signing secret"
                className="hover:bg-transparent hover:text-brand-cool"
              >
                <RotateCcw size={14} />
              </IconButton>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => onToggleActive(wh)}
                title={wh.active ? 'Disable' : 'Enable'}
                className="min-h-0 px-2 py-1 text-[11px] font-semibold text-text-secondary hover:bg-transparent hover:text-text-primary"
              >
                {wh.active ? 'Disable' : 'Enable'}
              </Button>
              <IconButton
                variant="danger"
                onClick={() => onDelete(wh.id)}
                title="Delete webhook"
                aria-label="Delete webhook"
                className="hover:bg-transparent"
              >
                <Trash2 size={14} />
              </IconButton>
            </div>
          </div>

          {logOpenId === wh.id && (
            <DeliveriesPanel webhookId={wh.id} />
          )}
        </div>
      ))}
    </div>
  )
}
