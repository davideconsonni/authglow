import type { ComponentPropsWithRef } from 'react'
import { cva, type VariantProps } from 'class-variance-authority'

import { cn } from '../../lib/utils'

const iconButtonVariants = cva(
  'inline-flex items-center justify-center rounded-lg transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-accent focus-visible:ring-offset-2 focus-visible:ring-offset-bg-primary disabled:cursor-not-allowed disabled:opacity-40',
  {
    variants: {
      variant: {
        primary: 'bg-gradient-cta text-white shadow-glow-accent hover:scale-[1.05] btn-cta',
        secondary:
          'border border-surface-2 bg-surface-1 text-text-secondary hover:bg-surface-2 hover:text-text-primary',
        ghost: 'text-text-muted hover:bg-surface-2 hover:text-text-primary',
        danger: 'text-text-muted hover:text-semantic-error',
        warning: 'text-text-muted hover:text-semantic-warning',
      },
      size: {
        sm: 'h-11 w-11',
        md: 'h-11 w-11',
      },
    },
    defaultVariants: {
      variant: 'ghost',
      size: 'sm',
    },
  },
)

export interface IconButtonProps
  extends ComponentPropsWithRef<'button'>,
    VariantProps<typeof iconButtonVariants> {
  /** Accessible name — icon-only buttons have no visible label. */
  'aria-label': string
}

/**
 * Icon-only button for table rows and toolbars. `aria-label` is required so
 * the control always has an accessible name; pass `title` when a native
 * tooltip is useful too.
 */
export function IconButton({
  className,
  variant,
  size,
  type = 'button',
  ...props
}: IconButtonProps) {
  return (
    <button
      type={type}
      className={cn(iconButtonVariants({ variant, size }), className)}
      {...props}
    />
  )
}
