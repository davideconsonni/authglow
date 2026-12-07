import type { ReactNode } from 'react'

import { cn } from '../../lib/utils'
import { FieldError } from '../shared/FieldError'

export interface FieldProps {
  /** Visible label, associated to the control through `htmlFor`. */
  label?: ReactNode
  /** `id` of the control this field wraps. */
  htmlFor?: string
  /** Helper text shown below the control when there is no error. */
  hint?: ReactNode
  /** Validation message; replaces the hint and renders through `FieldError`. */
  error?: ReactNode
  /** Marks the label with a required asterisk. */
  required?: boolean
  /** Override the derived `${htmlFor}-error` id. */
  errorId?: string
  className?: string
  children: ReactNode
}

/**
 * Label + hint + validation message around a form control. It replaces the
 * scattered label/`FieldError` pairs with one wrapper that keeps the markup
 * and the `aria-describedby` convention consistent.
 */
export function Field({
  label,
  htmlFor,
  hint,
  error,
  required = false,
  errorId,
  className,
  children,
}: FieldProps) {
  const resolvedErrorId = errorId ?? (htmlFor ? `${htmlFor}-error` : undefined)

  return (
    <div className={cn(className)}>
      {label && (
        <label htmlFor={htmlFor} className="mb-1 block text-xs font-medium text-text-muted">
          {label}
          {required && <span className="ml-0.5 text-semantic-error">*</span>}
        </label>
      )}
      {children}
      {error ? (
        <FieldError id={resolvedErrorId ?? 'field-error'}>{error}</FieldError>
      ) : (
        hint && <p className="mt-1 text-[11px] text-text-muted">{hint}</p>
      )}
    </div>
  )
}
