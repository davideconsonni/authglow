import { Check, Copy, Key } from 'lucide-react'

interface UserApiKeyRotatedDialogProps {
  rotatedKey: { api_key: string; name: string }
  copied: boolean
  onCopy: () => void
  onClose: () => void
}

export function UserApiKeyRotatedDialog({ rotatedKey, copied, onCopy, onClose }: UserApiKeyRotatedDialogProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center" data-testid="rotated-key-modal">
      <div
        className="absolute inset-0 bg-black/50"
        onClick={onClose}
      />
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
            <button
              onClick={onCopy}
              className="rounded-xl p-2 text-text-muted hover:bg-surface-3 hover:text-text-secondary transition-colors shrink-0"
              title="Copy new secret"
              data-testid="rotated-key-copy"
            >
              {copied ? (
                <Check size={16} className="text-semantic-success" />
              ) : (
                <Copy size={16} />
              )}
            </button>
          </div>
        </div>

        <button
          onClick={onClose}
          data-testid="rotated-key-done"
          className="w-full rounded-xl bg-gradient-cta px-4 py-2.5 text-sm font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02]"
        >
          Done
        </button>
      </div>
    </div>
  )
}
