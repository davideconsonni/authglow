import type { ComponentPropsWithRef, ReactNode } from 'react'
import { Loader2 } from 'lucide-react'
import { cva, type VariantProps } from 'class-variance-authority'

import { cn } from '../../lib/utils'

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-2 rounded-xl font-semibold transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-accent focus-visible:ring-offset-2 focus-visible:ring-offset-bg-primary disabled:cursor-not-allowed disabled:opacity-60',
  {
    variants: {
      variant: {
        primary:
          'bg-gradient-cta text-white shadow-glow-accent hover:scale-[1.02] active:scale-[0.98] btn-cta',
        secondary:
          'border border-surface-2 bg-surface-1 text-text-primary shadow-sm hover:border-brand-accent/40 hover:bg-surface-2 active:scale-[0.98]',
        ghost: 'text-text-secondary hover:bg-surface-2 hover:text-text-primary',
        danger:
          'bg-semantic-error text-white hover:bg-semantic-error/90 active:scale-[0.98] btn-cta',
      },
      size: {
        sm: 'min-h-[36px] px-3 py-1.5 text-xs',
        md: 'min-h-[44px] px-4 py-2 text-sm',
      },
    },
    defaultVariants: {
      variant: 'primary',
      size: 'md',
    },
  },
)

export interface ButtonProps
  extends ComponentPropsWithRef<'button'>,
    VariantProps<typeof buttonVariants> {
  /** Renders a spinner in place of the icon and disables the button. */
  loading?: boolean
  /** Icon shown before the label (hidden while `loading`). */
  icon?: ReactNode
}

/**
 * Single button primitive for the whole app. Variants mirror DESIGN.md
 * (§14): `primary` is the gradient CTA, `secondary` the outlined action,
 * `ghost` the text-only action and `danger` the destructive one.
 */
export function Button({
  className,
  variant,
  size,
  loading = false,
  icon,
  children,
  disabled,
  type = 'button',
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(buttonVariants({ variant, size }), className)}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading ? (
        <Loader2 size={size === 'sm' ? 14 : 16} className="animate-spin" aria-hidden="true" />
      ) : (
        icon
      )}
      {children}
    </button>
  )
}
