import { ScopePicker } from '../../components/shared/ScopePicker'
import { Button } from '../../components/ui/Button'
import { cn } from '../../lib/utils'
import { ColorField } from './OAuthClientFields'

export interface AdvancedSectionProps {
  allowedScopes: string
  setAllowedScopes: (v: string) => void
  homepageUri: string
  setHomepageUri: (v: string) => void
  logoUri: string
  setLogoUri: (v: string) => void
  termsUri: string
  setTermsUri: (v: string) => void
  privacyUri: string
  setPrivacyUri: (v: string) => void
  brandingMode: 'base' | 'light' | 'dark'
  setBrandingMode: (v: 'base' | 'light' | 'dark') => void
  modeBrand: Record<string, string>
  setModeBrand: (patch: Record<string, string>) => void
  branding: Record<string, string>
  setBranding: (v: Record<string, string>) => void
  accessTokenLifetime: number
  setAccessTokenLifetime: (v: number) => void
  refreshTokenLifetime: number
  setRefreshTokenLifetime: (v: number) => void
}

export function AdvancedSection(props: AdvancedSectionProps) {
  const {
    allowedScopes, setAllowedScopes, homepageUri, setHomepageUri, logoUri,
    setLogoUri, termsUri, setTermsUri, privacyUri, setPrivacyUri,
    brandingMode, setBrandingMode, modeBrand, setModeBrand, branding,
    setBranding, accessTokenLifetime, setAccessTokenLifetime,
    refreshTokenLifetime, setRefreshTokenLifetime,
  } = props

  return (
    <>
      <div>
        <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Allowed scopes</label>
        <ScopePicker value={allowedScopes} onChange={setAllowedScopes} placeholder="Add custom scope" />
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Homepage URI</label>
          <input value={homepageUri} onChange={e => setHomepageUri(e.target.value)} placeholder="https://app.example.com" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
        </div>
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Logo URI</label>
          <input value={logoUri} onChange={e => setLogoUri(e.target.value)} placeholder="https://app.example.com/logo.png" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
        </div>
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Terms URI</label>
          <input value={termsUri} onChange={e => setTermsUri(e.target.value)} placeholder="https://app.example.com/tos" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
        </div>
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Privacy URI</label>
          <input value={privacyUri} onChange={e => setPrivacyUri(e.target.value)} placeholder="https://app.example.com/privacy" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
        </div>
      </div>

      <div className="pt-3 border-t border-surface-2">
        <div className="mb-1 flex items-center justify-between">
          <h4 className="text-[11px] font-semibold text-text-muted uppercase tracking-wider">Consent Page Branding</h4>
          <div className="flex items-center gap-1" role="tablist" aria-label="Branding variant">
            {([['base', 'Shared'], ['light', 'Light'], ['dark', 'Dark']] as const).map(([m, l]) => (
              <Button
                key={m}
                type="button"
                role="tab"
                aria-selected={brandingMode === m}
                data-testid={`branding-mode-${m}`}
                onClick={() => setBrandingMode(m)}
                variant="ghost"
                size="sm"
                className={cn(
                  'min-h-0 rounded-lg px-2.5 py-1 text-[11px] font-medium',
                  brandingMode === m ? 'bg-brand-wash text-brand-accent hover:bg-brand-wash' : 'text-text-muted hover:bg-surface-2',
                )}
              >
                {l}
              </Button>
            ))}
          </div>
        </div>
        <p className="mb-3 text-[10px] text-text-muted">
          {brandingMode === 'base'
            ? 'Defaults for both themes: use these when the client has a single palette. The variants below only override the fields you fill in.'
            : brandingMode === 'light'
              ? 'Only set these if the light theme should differ from the Shared values. Leave empty to inherit.'
              : 'Only set these if the dark theme should differ from the Shared values. A light Shared surface inherited here is automatically darkened.'}
        </p>
        <div className="grid grid-cols-2 gap-3">
          <ColorField
            label="Primary color"
            value={modeBrand.primary_color || ''}
            swatchFallback={brandingMode === 'base' ? '#6366f1' : (branding.primary_color || '#6366f1')}
            placeholder={brandingMode === 'base' ? '#6366f1' : (branding.primary_color ? `shared: ${branding.primary_color}` : '#6366f1')}
            onChange={(v) => setModeBrand({ primary_color: v })}
          />
          <ColorField
            label="Surface color"
            value={modeBrand.surface_color || ''}
            swatchFallback={brandingMode === 'base' ? '#ffffff' : (branding.surface_color || '#ffffff')}
            placeholder={brandingMode === 'base' ? '#ffffff' : (branding.surface_color ? `shared: ${branding.surface_color}` : '#ffffff')}
            onChange={(v) => setModeBrand({ surface_color: v })}
          />
          <ColorField
            label="Text color"
            value={modeBrand.text_color || ''}
            swatchFallback={brandingMode === 'base' ? '#1a1a2e' : (branding.text_color || '#1a1a2e')}
            placeholder={brandingMode === 'base' ? 'auto (contrast)' : (branding.text_color ? `shared: ${branding.text_color}` : 'auto (contrast)')}
            onChange={(v) => setModeBrand({ text_color: v })}
          />
          <div>
            <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Border radius</label>
            <input
              value={modeBrand.border_radius || ''}
              onChange={(e) => setModeBrand({ border_radius: e.target.value })}
              placeholder={brandingMode === 'base' ? '12px' : (branding.border_radius ? `shared: ${branding.border_radius}` : '12px')}
              className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs font-mono text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
            />
          </div>
        </div>
        {brandingMode === 'base' && (
          <div className="grid grid-cols-2 gap-3 mt-3">
            <div>
              <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Font family (both themes)</label>
              <input value={branding.font_family || ''} onChange={e => setBranding({...branding, font_family: e.target.value})} placeholder="Inter, sans-serif" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            </div>
            <div>
              <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Logo URL</label>
              <input value={branding.logo_url || ''} onChange={e => setBranding({...branding, logo_url: e.target.value})} placeholder="https://app.example.com/logo.png" className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none" />
            </div>
          </div>
        )}
        <p className="mt-2 text-[10px] text-text-muted">Button text color is auto-derived from contrast when unset. The preview follows the current theme.</p>
      </div>

      <div className="grid grid-cols-2 gap-3 pt-3 border-t border-surface-2">
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Access token lifetime (s)</label>
          <input type="number" min={300} max={86400} value={accessTokenLifetime} onChange={e => setAccessTokenLifetime(Number(e.target.value))} className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary focus:border-brand-accent focus:outline-none" />
          <p className="mt-1 text-[10px] text-text-muted">5 min – 24 hours</p>
        </div>
        <div>
          <label className="mb-1.5 block text-[11px] font-medium text-text-muted">Refresh token lifetime (s)</label>
          <input type="number" min={3600} max={7776000} value={refreshTokenLifetime} onChange={e => setRefreshTokenLifetime(Number(e.target.value))} className="w-full rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs text-text-primary focus:border-brand-accent focus:outline-none" />
          <p className="mt-1 text-[10px] text-text-muted">1 hour – 90 days</p>
        </div>
      </div>
    </>
  )
}
