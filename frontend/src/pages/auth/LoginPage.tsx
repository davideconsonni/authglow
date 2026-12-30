import { useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { Mail, Loader2, RefreshCw } from 'lucide-react'
import { AuthLayout } from '../../components/auth/AuthLayout'
import { LoginForm } from '../../components/auth/LoginForm'
import { PasskeyLoginButton } from '../../components/auth/PasskeyLoginButton'
import { FederationLoginButtons } from '../../components/auth/FederationLoginButtons'
import { Banner } from '../../components/shared/Banner'
import { DemoCredentialsCard } from '../../components/shared/DemoCredentialsCard'
import { DemoInbox } from '../../components/shared/DemoInbox'
import { useDemoMeta } from '../../hooks/useDemoMeta'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { ROUTES } from '../../lib/constants'
import { api } from '../../lib/api'

export function LoginPage() {
  useDocumentTitle('Sign In')
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const redirect = searchParams.get('redirect')
  const state = location.state as { registered?: boolean; email?: string } | null
  const registered = state?.registered
  const registeredEmail = state?.email
  const { meta } = useDemoMeta()
  const [resending, setResending] = useState(false)
  const [resendSent, setResendSent] = useState(false)
  const [resendError, setResendError] = useState('')

  const handleResend = async () => {
    if (!registeredEmail) return
    setResending(true)
    setResendError('')
    try {
      await api.post('/api/email/resend-verification', { email: registeredEmail })
      setResendSent(true)
    } catch {
      setResendError("We couldn't resend the verification email. Please try again in a moment.")
    } finally {
      setResending(false)
    }
  }

  const redirectQuery = redirect ? `?redirect=${encodeURIComponent(redirect)}` : ''
  const linkClass =
    'inline-flex min-h-11 items-center px-2 font-medium text-brand-accent underline-offset-4 transition-colors hover:text-brand-cool hover:underline'

  return (
    <AuthLayout
      title="Welcome back"
      description="Sign in to your account to manage your identity and security."
    >
      {redirect && (
        <p className="text-sm text-text-secondary">
          You&apos;ll return to your application after signing in.
        </p>
      )}
      {registered && (
        <div className="rounded-xl border border-semantic-success/30 bg-semantic-success/10 px-4 py-3">
          <div className="flex items-center gap-2 text-xs text-semantic-success">
            <Mail size={14} className="shrink-0" aria-hidden="true" />
            <span role="status">
              Account created! Check your email for the verification link.
            </span>
          </div>
          {registeredEmail && (
            <div className="mt-2 space-y-2 border-t border-semantic-success/30 pt-2">
              {resendError && (
                <Banner variant="error" size="sm">
                  {resendError}
                </Banner>
              )}
              {resendSent && (
                <p role="status" className="text-xs text-semantic-success">
                  Verification email resent. Check your inbox.
                </p>
              )}
              <button
                type="button"
                onClick={handleResend}
                disabled={resending}
                aria-busy={resending}
                className="inline-flex min-h-11 items-center gap-1.5 text-xs font-medium text-semantic-success underline-offset-4 transition-colors hover:text-semantic-success/80 hover:underline disabled:opacity-60"
              >
                {resending ? (
                  <Loader2 size={12} className="animate-spin" aria-hidden="true" />
                ) : (
                  <RefreshCw size={12} aria-hidden="true" />
                )}
                {resending
                  ? 'Sending verification email...'
                  : resendSent
                    ? 'Resend verification email again'
                    : "Didn't receive the email? Resend"}
              </button>
            </div>
          )}
        </div>
      )}
      {meta.demo_mode && meta.demo_user_email && meta.demo_user_password && (
        <DemoCredentialsCard
          email={meta.demo_user_email}
          password={meta.demo_user_password}
        />
      )}
      {meta.demo_mode && registeredEmail && (
        <DemoInbox email={registeredEmail} />
      )}
      <LoginForm />
      <PasskeyLoginButton redirectTo={redirect && redirect.startsWith('/') && !redirect.startsWith('//') ? redirect : undefined} />
      <FederationLoginButtons context="dashboard" />
      <div className="flex flex-col items-center gap-1">
        <p className="text-sm text-text-secondary">
          Don&apos;t have an account?{' '}
          <Link to={`${ROUTES.AUTH.REGISTER}${redirectQuery}`} className={linkClass}>
            Create one
          </Link>
        </p>
        <p className="text-sm text-text-secondary">
          <Link to={`${ROUTES.AUTH.FORGOT_PASSWORD}${redirectQuery}`} className={linkClass}>
            Forgot your password?
          </Link>
        </p>
      </div>
    </AuthLayout>
  )
}
