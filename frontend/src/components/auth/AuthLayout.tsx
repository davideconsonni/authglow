import type { ReactNode } from 'react'
import { KeyRound, Fingerprint, Server } from 'lucide-react'
import { ThemeSwitcher } from '../shared/ThemeSwitcher'
import { BrandLogo } from '../brand/BrandLogo'
import { BrandWordmark } from '../brand/BrandWordmark'

interface AuthLayoutProps {
  children: ReactNode
  title: string
  description?: ReactNode
}

const TRUST_POINTS = [
  { icon: KeyRound, label: 'Secure OAuth 2.0 / OpenID Connect sign-in' },
  { icon: Fingerprint, label: 'Passkeys and multi-factor authentication' },
  { icon: Server, label: 'Self-hosted: your account stays on this server' },
] as const

export function AuthLayout({ children, title, description }: AuthLayoutProps) {
  return (
    <div className="relative flex min-h-screen bg-bg-primary">
      <div className="absolute right-4 top-4 z-20">
        <ThemeSwitcher size="sm" />
      </div>

      <aside
        aria-label="About AuthGlow"
        className="auth-hero hidden w-1/2 flex-col justify-between border-r border-surface-2 bg-bg-secondary p-12 relative overflow-hidden md:flex lg:p-16"
      >
        <BrandLogo className="relative z-10 h-16 w-auto self-start text-text-primary lg:h-20 xl:h-24" />

        <div className="relative z-10 space-y-8">
          <div className="space-y-3">
            <p className="text-3xl font-bold leading-tight text-text-primary lg:text-4xl">
              One secure sign-in for your apps.
            </p>
            <p className="max-w-md text-pretty leading-relaxed text-text-secondary">
              This sign-in is provided by a self-hosted <BrandWordmark /> instance. After we verify it is
              you, you will return to your application.
            </p>
          </div>

          <ul className="space-y-3">
            {TRUST_POINTS.map((point) => (
              <li key={point.label} className="flex items-start gap-3 text-sm text-text-secondary">
                <span className="icon-chip flex h-9 w-9 shrink-0 items-center justify-center rounded-xl">
                  <point.icon size={18} aria-hidden="true" />
                </span>
                <span className="pt-1.5">{point.label}</span>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative z-10 text-xs text-text-secondary">
          Protected by <BrandWordmark />
        </p>
      </aside>

      <main className="flex w-full flex-col items-center justify-center p-8 md:w-1/2">
        <div className="w-full max-w-md space-y-6">
          <BrandLogo className="h-14 w-auto text-text-primary md:hidden" />

          <div className="space-y-2">
            <h1 className="text-2xl font-bold text-text-primary md:text-3xl">{title}</h1>
            {description && (
              <p className="text-pretty text-sm leading-relaxed text-text-secondary">{description}</p>
            )}
          </div>

          {children}

          <p className="text-center text-xs text-text-secondary">
            Self-hosted with <BrandWordmark />. Need help signing in? Contact your administrator.
          </p>
        </div>
      </main>
    </div>
  )
}
