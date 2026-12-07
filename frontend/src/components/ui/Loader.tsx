import { Loader2 } from 'lucide-react'

import { cn } from '../../lib/utils'

const iconSizes = { sm: 16, md: 24, lg: 32 } as const

export interface LoaderProps {
  size?: keyof typeof iconSizes
  /** Visible message; also used as the accessible name. */
  message?: string
  /** Renders the spinner inline (toolbars, buttons) instead of a centred block. */
  inline?: boolean
  className?: string
}

/**
 * Spinner primitive. It replaces the ~100 inline `Loader2 + animate-spin`
 * snippets and absorbs the old `LoadingState` component.
 */
export function Loader({ size = 'lg', message, inline = false, className }: LoaderProps) {
  const spinner = (
    <Loader2
      size={iconSizes[size]}
      className="animate-spin text-brand-accent"
      aria-hidden="true"
    />
  )
  const accessibleName = message ?? 'Loading'

  if (inline) {
    return (
      <span
        role="status"
        aria-label={accessibleName}
        className={cn('inline-flex items-center gap-2', className)}
      >
        {spinner}
        {message && <span className="text-sm text-text-muted">{message}</span>}
      </span>
    )
  }

  return (
    <div
      role="status"
      aria-label={accessibleName}
      className={cn('flex flex-col items-center justify-center py-16 text-text-muted', className)}
    >
      {spinner}
      {message && <p className="mt-4 text-sm">{message}</p>}
    </div>
  )
}
