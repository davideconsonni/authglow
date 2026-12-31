import { Link } from 'react-router-dom'
import { AuthLayout } from '../../components/auth/AuthLayout'
import { RegisterForm } from '../../components/auth/RegisterForm'
import { BrandWordmark } from '../../components/brand/BrandWordmark'
import { ROUTES } from '../../lib/constants'

export function RegisterPage() {
  return (
    <AuthLayout
      title="Create your account"
      description={
        <>
          Get started with <BrandWordmark />. Your identity, your control.
        </>
      }
    >
      <RegisterForm />
      <p className="text-center text-sm text-text-muted">
        Already have an account?{' '}
        <Link to={ROUTES.AUTH.LOGIN} className="inline-flex min-h-11 items-center px-2 font-medium text-brand-accent underline-offset-4 transition-colors hover:text-brand-cool hover:underline">
          Sign in
        </Link>
      </p>
    </AuthLayout>
  )
}
