import { Check, Copy, Key } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import type { CreatedKey } from './adminApiKeyTypes'

interface ApiKeyCreatedDialogProps {
  createdKey: CreatedKey
  copied: boolean
  onCopy: () => void
  onClose: () => void
}

export function ApiKeyCreatedDialog({ createdKey, copied, onCopy, onClose }: ApiKeyCreatedDialogProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
        <div className="text-center space-y-2">
          <div className="rounded-2xl bg-semantic-success/10 p-3 inline-block">
            <Key size={24} className="text-semantic-success" />
          </div>
          <h3 className="text-lg font-semibold text-text-primary">API Key Created</h3>
          <p className="text-xs text-semantic-warning">
            Copy this key now. You won't be able to see it again.
          </p>
        </div>

        <div className="rounded-xl border border-surface-2 bg-surface-2 p-3">
          <div className="flex items-center justify-between mb-1">
            <span className="text-xs text-text-muted">{createdKey.name}</span>
            <span className="text-[10px] font-mono text-text-muted">{createdKey.key_id}</span>
          </div>
          <div className="flex items-center gap-2">
            <code className="flex-1 break-all text-sm font-mono text-text-primary">
              {createdKey.api_key}
            </code>
            <IconButton
              variant="ghost"
              size="md"
              onClick={onCopy}
              className="shrink-0 rounded-xl hover:bg-surface-3 hover:text-text-secondary"
              title="Copy key"
              aria-label="Copy key"
            >
              {copied ? <Check size={16} className="text-semantic-success" /> : <Copy size={16} />}
            </IconButton>
          </div>
        </div>

        {createdKey.filtered_scopes && createdKey.filtered_scopes.length > 0 && (
          <div
            role="alert"
            data-testid="scope-filter-warning"
            className="rounded-xl border border-semantic-warning/30 bg-semantic-warning/10 p-3 text-left"
          >
            <p className="text-xs font-medium text-semantic-warning">Some scopes were filtered</p>
            <p className="mt-1 text-xs text-text-secondary">
              Requested: <code className="font-mono">{createdKey.requested_scopes.join(', ') || '(none)'}</code>
            </p>
            <p className="text-xs text-text-secondary">
              Granted: <code className="font-mono">{createdKey.granted_scopes.join(', ') || '(none)'}</code>
            </p>
            <p className="text-xs text-text-secondary">
              Filtered: <code className="font-mono">{createdKey.filtered_scopes.join(', ')}</code>
            </p>
            <p className="mt-1 text-[11px] text-text-muted">
              These scopes were not granted because they are not available on the calling admin&apos;s account.
            </p>
          </div>
        )}

        <Button className="w-full" onClick={onClose}>
          Done
        </Button>
      </div>
    </div>
  )
}
