// @vitest-environment jsdom
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { BrandLogo } from './BrandLogo'
import { BrandWordmark } from './BrandWordmark'

describe('BrandLogo', () => {
  it('exposes an accessible AuthGlow name for the full lockup', () => {
    render(<BrandLogo />)
    expect(screen.getByRole('img', { name: 'AuthGlow' })).toBeInTheDocument()
  })

  it('renders the mark variant as decorative when requested', () => {
    const { container } = render(<BrandLogo variant="mark" decorative />)
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    expect(container.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  })

  it('uses unique gradient ids across instances', () => {
    const { container } = render(
      <>
        <BrandLogo />
        <BrandLogo variant="mark" />
      </>,
    )
    const ids = Array.from(container.querySelectorAll('linearGradient, radialGradient')).map(
      (el) => el.id,
    )
    expect(ids.length).toBeGreaterThan(0)
    expect(new Set(ids).size).toBe(ids.length)
  })
})

describe('BrandWordmark', () => {
  it('renders AuthGlow with the red accent on Glow', () => {
    const { container } = render(<BrandWordmark />)
    expect(container).toHaveTextContent('AuthGlow')
    const glow = container.querySelector('span > span')
    expect(glow).toHaveTextContent('Glow')
    expect(glow).toHaveClass('text-[#dc2626]')
  })
})
