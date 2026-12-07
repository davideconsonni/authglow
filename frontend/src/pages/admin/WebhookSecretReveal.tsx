import { X } from 'lucide-react'
import { CopyButton } from '../../components/shared/CopyButton'
import { Button } from '../../components/ui/Button'
import { IconButton } from '../../components/ui/IconButton'

interface WebhookSecretRevealProps {
  secret: string
  onClose: () => void
}

export function WebhookSecretReveal({ secret, onClose }: WebhookSecretRevealProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" data-testid="secret-reveal-modal">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative z-10 w-full max-w-lg rounded-2xl border border-surface-2 bg-bg-primary p-6 shadow-glow-accent">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-text-primary">Signing Secret</h3>
          <IconButton variant="ghost" onClick={onClose} aria-label="Close" className="hover:bg-transparent hover:text-text-secondary">
            <X size={16} />
          </IconButton>
        </div>
        <p className="mt-2 text-xs text-semantic-warning">
          Copy it now: it is shown <strong>only once</strong>. Losing it means rotating the secret.
        </p>
        <div className="mt-3 flex items-center gap-2 rounded-xl border border-surface-2 bg-surface-2/50 p-3">
          <code className="min-w-0 flex-1 break-all font-mono text-xs text-text-primary" data-testid="secret-reveal-value">{secret}</code>
          <CopyButton text={secret} label="Copy" />
        </div>
        <Button className="mt-4 w-full" onClick={onClose}>
          I've copied the secret
        </Button>
      </div>
    </div>
  )
}
