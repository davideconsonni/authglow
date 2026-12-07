import { Check, Copy, Key } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'
import type { RotatedKey } from './adminApiKeyTypes'

interface ApiKeyRotatedDialogProps {
  rotatedKey: RotatedKey
  copied: boolean
  onCopy: () => void
  onClose: () => void
}

export function ApiKeyRotatedDialog({ rotatedKey, copied, onCopy, onClose }: ApiKeyRotatedDialogProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center" data-testid="rotated-key-modal">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative z-10 w-full max-w-md rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4 shadow-glow-accent">
        <div className="text-center space-y-2">
          <div className="rounded-2xl bg-semantic-success/10 p-3 inline-block">
            <Key size={24} className="text-semantic-success" />
          </div>
          <h3 className="text-lg font-semibold text-text-primary">API Key Secret Regenerated</h3>
          <p className="text-xs text-semantic-warning">
            Copy this secret now. You will not be able to see it again.
          </p>
        </div>

        <div className="rounded-xl border border-surface-2 bg-surface-2 p-3">
          <div className="flex items-center justify-between mb-1">
            <span className="text-xs text-text-muted">{rotatedKey.name}</span>
          </div>
          <div className="flex items-center gap-2">
            <code
              data-testid="rotated-key-value"
              className="flex-1 min-w-0 break-words text-sm font-mono text-text-primary sm:whitespace-nowrap sm:break-normal"
            >
              {rotatedKey.api_key}
            </code>
            <IconButton
              variant="ghost"
              size="md"
              onClick={onCopy}
              className="shrink-0 rounded-xl hover:bg-surface-3 hover:text-text-secondary"
              title="Copy new secret"
              aria-label="Copy new secret"
              data-testid="rotated-key-copy"
            >
              {copied ? (
                <Check size={16} className="text-semantic-success" />
              ) : (
                <Copy size={16} />
              )}
            </IconButton>
          </div>
        </div>

        <Button className="w-full" onClick={onClose} data-testid="rotated-key-done">
          Done
        </Button>
      </div>
    </div>
  )
}
