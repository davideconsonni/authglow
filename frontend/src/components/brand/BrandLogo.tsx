import { useId } from 'react'
import { cn } from '../../lib/utils'

interface BrandLogoProps {
  variant?: 'full' | 'mark'
  className?: string
  decorative?: boolean
}

export function BrandLogo({ variant = 'full', className, decorative = false }: BrandLogoProps) {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, '')
  const haloId = `ag-halo-${uid}`
  const strokeId = `ag-stroke-${uid}`
  const coreId = `ag-core-${uid}`
  const a11y = decorative
    ? { 'aria-hidden': true as const }
    : { role: 'img', 'aria-label': 'AuthGlow' }

  if (variant === 'mark') {
    return (
      <svg viewBox="0 0 64 64" width={64} height={64} className={cn('shrink-0', className)} {...a11y}>
        <defs>
          <radialGradient id={haloId} cx="50%" cy="50%" r="55%">
            <stop offset="0%" stopColor="#f45b3c" stopOpacity="0.3" />
            <stop offset="70%" stopColor="#dc2626" stopOpacity="0.06" />
            <stop offset="100%" stopColor="#dc2626" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={strokeId} x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#f45b3c" />
            <stop offset="68%" stopColor="#dc2626" />
            <stop offset="100%" stopColor="#0e7490" />
          </linearGradient>
          <linearGradient id={coreId} x1="0%" y1="0%" x2="0%" y2="100%">
            <stop offset="0%" stopColor="#ff7a5c" />
            <stop offset="100%" stopColor="#b91c1c" />
          </linearGradient>
        </defs>

        <g transform="translate(4, 4)">
          <circle cx="28" cy="28" r="27" fill={`url(#${haloId})`} />
          <path
            d="M28 5.5 L46 13.5 V28.5 C46 39.1 38.3 47.5 28 51 C17.7 47.5 10 39.1 10 28.5 V13.5 Z"
            fill="var(--color-bg-primary)"
            stroke={`url(#${strokeId})`}
            strokeWidth="2.4"
            strokeLinejoin="round"
          />
          <path
            d="M28 10.5 L41.5 16.5 V28.2 C41.5 36.4 35.6 43 28 45.8"
            fill="none"
            stroke="#38bdd2"
            strokeOpacity="0.45"
            strokeWidth="1.2"
            strokeLinecap="round"
          />
          <circle cx="28" cy="24.5" r="4.6" fill={`url(#${coreId})`} />
          <path
            d="M25.6 28.2 H30.4 L31.6 37.5 H24.4 Z"
            fill={`url(#${coreId})`}
            strokeLinejoin="round"
          />
        </g>
      </svg>
    )
  }

  return (
    <svg viewBox="0 0 264 64" width={264} height={64} className={cn('shrink-0', className)} {...a11y}>
      <defs>
        <radialGradient id={haloId} cx="50%" cy="50%" r="55%">
          <stop offset="0%" stopColor="#f45b3c" stopOpacity="0.3" />
          <stop offset="70%" stopColor="#dc2626" stopOpacity="0.06" />
          <stop offset="100%" stopColor="#dc2626" stopOpacity="0" />
        </radialGradient>
        <linearGradient id={strokeId} x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#f45b3c" />
          <stop offset="68%" stopColor="#dc2626" />
          <stop offset="100%" stopColor="#0e7490" />
        </linearGradient>
        <linearGradient id={coreId} x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#ff7a5c" />
          <stop offset="100%" stopColor="#b91c1c" />
        </linearGradient>
      </defs>

      <g transform="translate(6, 4)">
        <circle cx="28" cy="28" r="27" fill={`url(#${haloId})`} />
        <path
          d="M28 5.5 L46 13.5 V28.5 C46 39.1 38.3 47.5 28 51 C17.7 47.5 10 39.1 10 28.5 V13.5 Z"
          fill="var(--color-bg-primary)"
          stroke={`url(#${strokeId})`}
          strokeWidth="2.4"
          strokeLinejoin="round"
        />
        <path
          d="M28 10.5 L41.5 16.5 V28.2 C41.5 36.4 35.6 43 28 45.8"
          fill="none"
          stroke="#38bdd2"
          strokeOpacity="0.45"
          strokeWidth="1.2"
          strokeLinecap="round"
        />
        <circle cx="28" cy="24.5" r="4.6" fill={`url(#${coreId})`} />
        <path
          d="M25.6 28.2 H30.4 L31.6 37.5 H24.4 Z"
          fill={`url(#${coreId})`}
          strokeLinejoin="round"
        />
      </g>

      <text
        x="70"
        y="41"
        fill="currentColor"
        fontFamily="'IBM Plex Sans', 'Segoe UI', Roboto, sans-serif"
        fontSize="27"
        fontWeight="700"
        letterSpacing="-0.025em"
      >
        Auth<tspan fill="#dc2626">Glow</tspan>
      </text>
    </svg>
  )
}
