import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { Loader2, Mail } from 'lucide-react'
import { api } from '../../lib/api'
import { useAuth } from '../../hooks/useAuth'

const schema = z.object({
  new_email: z.string().email('Invalid email'),
  password: z.string().min(1, 'Password is required'),
})

type FormData = z.infer<typeof schema>

export function ChangeEmailForm() {
  const { user } = useAuth()
  const [success, setSuccess] = useState(false)
  const [error, setError] = useState('')

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FormData>({ resolver: zodResolver(schema) })

  const onSubmit = async (data: FormData) => {
    setError('')
    setSuccess(false)
    try {
      await api.post('/api/profile/me/change-email', data)
      setSuccess(true)
      reset()
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : ''
      setError(message || 'Email change failed')
    }
  }

  return (
    <div className="rounded-2xl border border-surface-2 bg-surface-1 p-6 space-y-4">
      <div className="flex items-center gap-3">
        <Mail size={20} className="text-brand-cool" />
        <h3 className="text-sm font-semibold text-text-primary">Change Email</h3>
      </div>
      {success && <div role="status" className="rounded-xl bg-semantic-success/10 px-4 py-2 text-xs text-semantic-success">Verification email sent to new address</div>}
      {error && <div role="alert" className="rounded-xl bg-semantic-error/10 px-4 py-2 text-xs text-semantic-error">{error}</div>}
      <form onSubmit={handleSubmit(onSubmit)} className="space-y-3">
        <input type="hidden" autoComplete="username" value={user?.email ?? ''} />
        <div>
          <label htmlFor="change-email-new" className="mb-1 block text-xs font-medium text-text-secondary">New email address</label>
          <input
            id="change-email-new"
            {...register('new_email')}
            type="email"
            autoComplete="email"
            placeholder="New email address"
            className="w-full rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent"
          />
          {errors.new_email && <p className="mt-1 text-xs text-semantic-error">{errors.new_email.message}</p>}
        </div>
        <div>
          <label htmlFor="change-email-password" className="mb-1 block text-xs font-medium text-text-secondary">Current password</label>
          <input
            id="change-email-password"
            type="password"
            autoComplete="current-password"
            {...register('password')}
            placeholder="Confirm with password"
            className="w-full rounded-xl border border-border-control bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent"
          />
          {errors.password && <p className="mt-1 text-xs text-semantic-error">{errors.password.message}</p>}
        </div>
        <button type="submit" disabled={isSubmitting} className="btn-cta flex min-h-11 items-center gap-2 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02] active:scale-[0.98]">
          {isSubmitting ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : null}
          Change email
        </button>
      </form>
    </div>
  )
}
