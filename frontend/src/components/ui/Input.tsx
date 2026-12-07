import type { ComponentPropsWithRef } from 'react'

import { cn } from '../../lib/utils'

export interface InputProps extends ComponentPropsWithRef<'input'> {
  /** Switches the border to the error colour and sets `aria-invalid`. */
  invalid?: boolean
}

/**
 * Text input with the tokens from DESIGN.md (§15). Focus is always visible
 * and the border is never pure black.
 */
export function Input({ className, invalid = false, ...props }: InputProps) {
  return (
    <input
      aria-invalid={invalid || undefined}
      className={cn(
        'w-full rounded-xl border bg-surface-1 px-4 py-2.5 text-sm text-text-primary transition-colors placeholder:text-text-muted focus:border-brand-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-60',
        invalid ? 'border-semantic-error' : 'border-surface-2',
        className,
      )}
      {...props}
    />
  )
}
