interface DemoCredentialsCardProps {
  email: string
  password: string
  /** When provided, the card is clickable and fills the sign-in form. */
  onFill?: () => void
  testId?: string
}

export function DemoCredentialsCard({
  email,
  password,
  onFill,
  testId = 'demo-credentials',
}: DemoCredentialsCardProps) {
  const className = [
    'mb-4 rounded-xl border border-border-control bg-bg-secondary px-4 py-3 text-sm',
    onFill
      ? 'cursor-pointer transition-colors hover:border-brand-accent focus-visible:border-brand-accent'
      : '',
  ]
    .filter(Boolean)
    .join(' ')

  const content = (
    <>
      <p className="mb-1 font-semibold text-text-primary">
        Demo credentials{' '}
        <span className="font-normal text-text-secondary">
          {onFill ? '— click to fill' : '— use these to sign in'}
        </span>
      </p>
      <p className="break-all font-mono text-xs text-text-secondary">
        <span className="text-text-secondary">Email: </span>
        {email}
      </p>
      <p className="mt-0.5 break-all font-mono text-xs text-text-secondary">
        <span className="text-text-secondary">Password: </span>
        {password}
      </p>
    </>
  )

  if (!onFill) {
    return (
      <div data-testid={testId} className={className}>
        {content}
      </div>
    )
  }

  return (
    <div
      data-testid={testId}
      role="button"
      tabIndex={0}
      title="Click to fill credentials"
      aria-label="Click to fill demo credentials into the sign-in form"
      onClick={onFill}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onFill()
        }
      }}
      className={className}
    >
      {content}
    </div>
  )
}
