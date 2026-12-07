import { FieldError } from '../../components/shared/FieldError'
import { cn } from '../../lib/utils'
import { ALL_GRANT_TYPES, type GrantType } from './oauthClientConfig'

export function ColorField(props: {
  label: string
  value: string
  swatchFallback: string
  placeholder?: string
  onChange: (v: string) => void
}) {
  const { label, value, swatchFallback, placeholder, onChange } = props
  return (
    <div>
      <label className="mb-1.5 block text-[11px] font-medium text-text-muted">{label}</label>
      <div className="flex gap-2">
        <input
          type="color"
          value={value || swatchFallback}
          onChange={(e) => onChange(e.target.value)}
          className="h-8 w-8 rounded border border-surface-2 bg-surface-1 cursor-pointer"
          aria-label={`${label} color picker`}
        />
        <input
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className="flex-1 rounded-lg border border-surface-2 bg-surface-1 px-3 py-1.5 text-xs font-mono text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
        />
      </div>
    </div>
  )
}

export function TextInput(props: {
  value: string
  onChange: (v: string) => void
  placeholder?: string
  'data-testid'?: string
  type?: string
  autoFocus?: boolean
}) {
  return (
    <input
      type={props.type || 'text'}
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
      placeholder={props.placeholder}
      data-testid={props['data-testid']}
      autoFocus={props.autoFocus}
      className="w-full rounded-xl border border-surface-2 bg-surface-1 px-4 py-2.5 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20"
    />
  )
}

export interface IdentityFieldsProps {
  name: string
  setName: (v: string) => void
  description: string
  setDescription: (v: string) => void
  formErrors: Record<string, string>
  setFormErrors: (v: Record<string, string>) => void
}

export function IdentityFields({ name, setName, description, setDescription, formErrors, setFormErrors }: IdentityFieldsProps) {
  return (
    <div className="space-y-4">
      <div>
        <label className="mb-1 block text-[11px] font-medium text-text-secondary">Application name <span className="text-semantic-error">*</span></label>
        <TextInput value={name} onChange={v => { setName(v); setFormErrors({...formErrors, name: ''}) }} placeholder="My Application" data-testid="client-name-input" autoFocus />
        {formErrors.name && <FieldError id="client-name-error">{formErrors.name}</FieldError>}
      </div>

      <div>
        <label className="mb-1 block text-[11px] font-medium text-text-secondary">Description</label>
        <textarea value={description} onChange={e => setDescription(e.target.value)} placeholder="What does this client do?" rows={2} className="w-full rounded-xl border border-surface-2 bg-surface-1 px-3 py-2 text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none focus:ring-2 focus:ring-brand-accent/20 resize-y" />
      </div>
    </div>
  )
}

export interface GrantTypesFieldProps {
  grantTypes: GrantType[]
  toggleGrantType: (g: GrantType) => void
  error?: string
}

export function GrantTypesField({ grantTypes, toggleGrantType, error }: GrantTypesFieldProps) {
  return (
    <div>
      <label className="mb-1.5 block text-[11px] font-medium text-text-secondary">Grant types <span className="text-semantic-error">*</span></label>
      <div className="space-y-1">
        {ALL_GRANT_TYPES.map(g => (
          <label key={g.id} className={cn(
            'flex items-center gap-2 rounded-lg px-2.5 py-1.5 cursor-pointer transition-colors',
            grantTypes.includes(g.id) ? 'bg-brand-wash' : 'hover:bg-surface-2'
          )}>
            <input
              type="checkbox"
              checked={grantTypes.includes(g.id)}
              onChange={() => toggleGrantType(g.id)}
              data-testid={`grant-${g.id}`}
              className="h-3.5 w-3.5 rounded border-surface-3 text-brand-accent focus:ring-brand-accent/20"
            />
            <span className="text-xs text-text-primary">{g.label}</span>
          </label>
        ))}
      </div>
      {error && <FieldError id="client-grants-error">{error}</FieldError>}
    </div>
  )
}
