import type { ComponentPropsWithRef } from 'react'

import { cn } from '../../lib/utils'

export interface TableProps extends ComponentPropsWithRef<'table'> {
  /** Classes for the rounded, scrollable container around the table. */
  containerClassName?: string
}

/** Rounded card that contains the table and scrolls horizontally on mobile. */
export function Table({ className, containerClassName, ...props }: TableProps) {
  return (
    <div
      className={cn(
        'overflow-x-auto rounded-2xl border border-surface-2 bg-surface-1',
        containerClassName,
      )}
    >
      <table className={cn('w-full', className)} {...props} />
    </div>
  )
}

export function TableHeader({ className, ...props }: ComponentPropsWithRef<'thead'>) {
  return <thead className={cn('border-b border-surface-2', className)} {...props} />
}

export function TableBody({ className, ...props }: ComponentPropsWithRef<'tbody'>) {
  return <tbody className={cn('divide-y divide-surface-2', className)} {...props} />
}

export function TableRow({ className, ...props }: ComponentPropsWithRef<'tr'>) {
  return <tr className={cn('hover:bg-surface-2/50', className)} {...props} />
}

export function TableHead({ className, ...props }: ComponentPropsWithRef<'th'>) {
  return (
    <th
      className={cn(
        'px-4 py-2.5 text-left text-xs font-medium uppercase text-text-muted',
        className,
      )}
      {...props}
    />
  )
}

export function TableCell({ className, ...props }: ComponentPropsWithRef<'td'>) {
  return (
    <td className={cn('px-4 py-2.5 text-sm text-text-secondary', className)} {...props} />
  )
}
