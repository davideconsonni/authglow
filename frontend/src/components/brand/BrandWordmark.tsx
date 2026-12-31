interface BrandWordmarkProps {
  className?: string
}

export function BrandWordmark({ className }: BrandWordmarkProps) {
  return (
    <span className={className}>
      Auth<span className="text-[#dc2626]">Glow</span>
    </span>
  )
}
