import type { ComponentPropsWithRef } from 'react'
import { Search, X } from 'lucide-react'

import { cn } from '../../lib/utils'
import { Input } from './Input'

export interface SearchInputProps extends ComponentPropsWithRef<'input'> {
  /** Clears the current query. The clear button only renders when provided. */
  onClear?: () => void
  /** Classes for the relative wrapper (width, flex). */
  containerClassName?: string
}

/**
 * Search field with a leading icon and an optional clear button. Replaces
 * the hand-written `relative + Search icon + input` blocks in the admin
 * pages.
 */
export function SearchInput({
  className,
  containerClassName,
  value,
  onChange,
  onClear,
  placeholder = 'Search...',
  'aria-label': ariaLabel,
  ...props
}: SearchInputProps) {
  const hasValue = value !== undefined && value !== ''

  return (
    <div className={cn('relative', containerClassName)}>
      <Search
        size={16}
        className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-text-muted"
        aria-hidden="true"
      />
      <Input
        type="search"
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        aria-label={ariaLabel ?? placeholder}
        className={cn('pl-10', hasValue && onClear && 'pr-12', className)}
        {...props}
      />
      {hasValue && onClear && (
        <button
          type="button"
          onClick={onClear}
          aria-label="Clear search"
          className="absolute right-0.5 top-1/2 inline-flex min-h-11 min-w-11 -translate-y-1/2 items-center justify-center rounded-lg text-text-muted transition-colors hover:bg-surface-2 hover:text-text-primary"
        >
          <X size={16} aria-hidden="true" />
        </button>
      )}
    </div>
  )
}
