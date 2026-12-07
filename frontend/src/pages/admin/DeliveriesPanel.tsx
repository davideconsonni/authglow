import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { Loader } from '../../components/ui/Loader'
import { formatDateTime } from '../../lib/utils'
import { Check, X } from 'lucide-react'
import type { Delivery } from './webhookTypes'

export function DeliveriesPanel({ webhookId }: { webhookId: string }) {
  const { data: deliveries, isLoading } = useApiQuery<Delivery[]>(
    queryKeys.admin.webhookDeliveries(webhookId),
    `/api/admin/webhooks/${webhookId}/deliveries`,
  )

  if (isLoading) {
    return <div className="border-t border-surface-2 px-5 py-3"><Loader size="sm" inline /></div>
  }
  if (!deliveries || deliveries.length === 0) {
    return (
      <div className="border-t border-surface-2 px-5 py-3" data-testid="deliveries-panel-empty">
        <p className="text-xs text-text-muted">No deliveries recorded yet.</p>
      </div>
    )
  }
  return (
    <div className="border-t border-surface-2 px-5 py-3" data-testid="deliveries-panel">
      <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-text-muted">
        Recent deliveries (newest → oldest, max 20)
      </p>
      <div className="space-y-1">
        {deliveries.map((d) => (
          <div key={d.id} className="flex items-center gap-2 rounded-lg bg-surface-2/40 px-2.5 py-1.5 text-[11px]">
            {d.ok ? (
              <Check size={12} className="shrink-0 text-semantic-success" />
            ) : (
              <X size={12} className="shrink-0 text-semantic-error" />
            )}
            <code className="font-mono text-text-secondary">{d.event_type}</code>
            <span className="text-text-muted">· attempt {d.attempt}</span>
            {d.status_code !== null && <span className="text-text-muted">· HTTP {d.status_code}</span>}
            {d.error && <span className="truncate text-semantic-error">{d.error}</span>}
            <span className="ml-auto shrink-0 text-text-muted">{formatDateTime(d.delivered_at)}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
