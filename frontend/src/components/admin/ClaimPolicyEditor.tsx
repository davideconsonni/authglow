// Shared visual token-builder used by the OAuth-client and API-key admin
// tabs. Both tabs edit the same `ClaimRulePayload` shape against the same
// PUT/DELETE endpoints; only the subject (client vs key), the available
// sources and a couple of copy/testid details differ.
//
// The editor owns the draft state, validation, save/revert flow and the
// modal chrome. The wrappers (`TokenClaimsTab`, `ApiKeyClaimsTab`) only
// supply the endpoint, the source configuration and the context-specific
// extras (API-key strip, REPLACE banner, testids).

import { useEffect, useRef, useState } from 'react'
import {
  AlertCircle, AlertTriangle, Check, CheckCircle2,
  Database, HelpCircle, Loader2, Pencil, Plus,
  Save, Sparkles, Trash2, X,
} from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { cn } from '../../lib/utils'
import { Banner } from '../../components/shared/Banner'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { ClaimTemplatePicker, type ClaimTemplate } from './ClaimTemplatePicker'
import { notify } from '../../stores/toastStore'
import {
  BASE_SOURCES,
  OIDC_STANDARD_CLAIMS,
  RESERVED_CLAIMS,
  STANDARD_FIELDS,
  TARGET_OPTIONS,
  USER_FIELD_PICKER,
  type ClaimPolicyEditorProps,
  type ClaimPolicyResponse,
  type ClaimRulePayload,
  type ClaimSource,
  type ClaimSourceConfig,
  type ClaimTarget,
} from './claimPolicyConfig'

// ---------------------------------------------------------------------------
// Inline help tooltip
// ---------------------------------------------------------------------------

function HelpTooltip({ text }: { text: string }) {
  return (
    <span className="group relative inline-flex">
      <HelpCircle
        size={12}
        className="cursor-help text-text-muted transition-colors hover:text-text-secondary"
      />
      <span className="pointer-events-none absolute bottom-full left-1/2 z-50 mb-1.5 -translate-x-1/2 whitespace-normal rounded-lg border border-surface-2 bg-bg-primary p-2 text-[10px] text-text-secondary shadow-lg opacity-0 transition-opacity group-hover:opacity-100 w-52 text-left leading-relaxed">
        {text}
      </span>
    </span>
  )
}

// ---------------------------------------------------------------------------
// Validation
// ---------------------------------------------------------------------------

type FieldNameStatus =
  | { kind: 'ok'; message: string }
  | { kind: 'standard'; message: string }
  | { kind: 'uri'; message: string }
  | { kind: 'reserved'; message: string }
  | { kind: 'invalid'; message: string }
  | { kind: 'empty'; message: string }

function validateFieldName(name: string): FieldNameStatus {
  if (!name) return { kind: 'empty', message: 'Give this field a name.' }
  if (RESERVED_CLAIMS.has(name)) {
    return { kind: 'reserved', message: `"${name}" is managed automatically — pick a different name.` }
  }
  if (OIDC_STANDARD_CLAIMS.has(name)) {
    return { kind: 'standard', message: 'Standard field — recognized by all OAuth apps.' }
  }
  if (/^[a-zA-Z][a-zA-Z0-9+.\\-]*:[^\s]+$/.test(name)) {
    return { kind: 'uri', message: 'Valid custom field name (full URL format).' }
  }
  return {
    kind: 'invalid',
    message: `Custom names must be a full URL — try https://yourapp.com/claims/${name || 'field_name'}.`,
  }
}

function statusColor(status: FieldNameStatus): string {
  switch (status.kind) {
    case 'ok': case 'uri': case 'standard':
      return 'border-semantic-success/40 focus:border-semantic-success'
    case 'reserved': case 'invalid':
      return 'border-semantic-error/50 focus:border-semantic-error'
    case 'empty':
      return 'border-surface-2 focus:border-brand-accent'
  }
}

// ---------------------------------------------------------------------------
// Empty rule factory
// ---------------------------------------------------------------------------

function emptyRule(): ClaimRulePayload {
  return {
    claim_name: '',
    source: 'user_field',
    source_config: {},
    include_in: ['access_token'],
    required_scope: null,
    description: null,
  }
}

// ---------------------------------------------------------------------------
// Mock preview value
// ---------------------------------------------------------------------------

function mockValue(rule: ClaimRulePayload): string {
  if (rule.source === 'rbac_roles') return '["admin", "editor"]'
  if (rule.source === 'rbac_permissions') return '["users.read", "users.write"]'
  if (rule.source === 'user_field') return `<user.${rule.source_config.user_field ?? '?'}>`
  if (rule.source === 'api_key_field') return `<api_key.${rule.source_config.api_key_field ?? '?'}>`
  if (rule.source === 'static') return JSON.stringify(rule.source_config.value ?? null)
  return '<jwt_meta>'
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function ClaimPolicyEditor({
  onClose,
  queryKey,
  policyUrl,
  subjectName,
  subjectId,
  testIds,
  claimNamePlaceholder,
  emptyStateHint,
  scopePlaceholder,
  scopeHelpText,
  sources = BASE_SOURCES,
  sourceConfigPickers = [USER_FIELD_PICKER],
  sourceGridClassName = 'grid-cols-2 gap-1.5 sm:grid-cols-4',
  sourceHelpText = "Choose where the system should look to find this data. Most common: pull it from the user's profile.",
  showCounter = false,
  rulesListTestId,
  extraHeaderBadge,
  contextStrip,
  topBanner,
  templatePicker,
}: ClaimPolicyEditorProps) {
  // ----- Load policy -----
  const {
    data: policy,
    refetch: refetchPolicy,
    isLoading: policyLoading,
  } = useApiQuery<ClaimPolicyResponse>([...queryKey, subjectId], policyUrl)

  // ----- Editable draft -----
  const [draft, setDraft] = useState<ClaimRulePayload[]>([])
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (policy) {
      setDraft(policy.rules.map(r => ({ ...r, source_config: { ...r.source_config } })))
      setDirty(false)
    }
  }, [policy])

  // ----- Edit helpers -----
  const updateRule = (idx: number, patch: Partial<ClaimRulePayload>) => {
    setDraft(d => d.map((r, i) => (i === idx ? { ...r, ...patch } : r)))
    setDirty(true)
  }
  const addRule = (rule: ClaimRulePayload) => {
    setDraft(d => [...d, rule])
    setDirty(true)
  }
  const removeRule = (idx: number) => {
    setDraft(d => d.filter((_, i) => i !== idx))
    setDirty(true)
  }

  // ----- Add/Edit form state -----
  const [formMode, setFormMode] = useState<'closed' | 'add' | 'edit'>('closed')
  const [editIdx, setEditIdx] = useState<number | null>(null)
  const [formDraft, setFormDraft] = useState<ClaimRulePayload>(() => emptyRule())
  const formStatus = validateFieldName(formDraft.claim_name)

  const openAddForm = () => {
    setFormDraft(emptyRule())
    setEditIdx(null)
    setFormMode('add')
    setError(null)
  }
  const openEditForm = (idx: number) => {
    const r = draft[idx]
    setFormDraft({ ...r, source_config: { ...r.source_config } })
    setEditIdx(idx)
    setFormMode('edit')
    setError(null)
  }
  const closeForm = () => {
    setFormMode('closed')
    setEditIdx(null)
    setFormDraft(emptyRule())
    setError(null)
  }
  const submitForm = () => {
    if (formStatus.kind === 'invalid' || formStatus.kind === 'reserved' || formStatus.kind === 'empty') {
      setError('Fix the field name before saving.')
      return
    }
    if (formDraft.include_in.length === 0) {
      setError('Pick at least one token to send this data to.')
      return
    }
    const missingConfig = sourceConfigPickers.find(
      p => formDraft.source === p.source && !formDraft.source_config[p.configKey],
    )
    if (missingConfig) {
      setError(missingConfig.errorMessage)
      return
    }
    if (formDraft.source === 'static' && (formDraft.source_config.value === undefined || formDraft.source_config.value === null)) {
      setError('Enter the fixed value.')
      return
    }
    if (formMode === 'edit' && editIdx !== null) {
      updateRule(editIdx, formDraft)
    } else {
      addRule(formDraft)
    }
    closeForm()
  }

  // ----- Save / revert -----
  const handleSave = async () => {
    if (!dirty || saving) return
    setSaving(true)
    setError(null)
    try {
      await api.put(policyUrl, { rules: draft })
      notify.success('Custom data saved.')
      setDirty(false)
      await refetchPolicy()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save')
    } finally {
      setSaving(false)
    }
  }
  const handleRevert = () => {
    if (!policy) return
    setDraft(policy.rules.map(r => ({ ...r, source_config: { ...r.source_config } })))
    setDirty(false)
    setError(null)
  }
  const handleDeleteAll = async () => {
    if (!confirm('Remove all custom rules? The token will go back to including only standard fields.')) return
    setSaving(true)
    setError(null)
    try {
      await api.delete(policyUrl)
      notify.success('Removed custom rules.')
      setDirty(false)
      await refetchPolicy()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed')
    } finally {
      setSaving(false)
    }
  }

  // ----- Template gallery -----
  const applyTemplate = (t: ClaimTemplate) => {
    // The server already resolved the namespaced claim_name, so the
    // template maps straight onto a rule — no form round-trip needed.
    addRule({
      claim_name: t.claim_name,
      source: t.source as ClaimSource,
      source_config: { ...t.source_config } as ClaimSourceConfig,
      include_in: [...t.include_in] as ClaimTarget[],
      required_scope: t.required_scope ?? null,
      description: null,
    })
    notify.success(`Added "${t.label}" from the template gallery.`)
  }

  // ----- beforeunload + dirty close -----
  useEffect(() => {
    if (!dirty) return
    const h = (e: BeforeUnloadEvent) => { e.preventDefault() }
    window.addEventListener('beforeunload', h)
    return () => window.removeEventListener('beforeunload', h)
  }, [dirty])

  const [showDirtyConfirm, setShowDirtyConfirm] = useState(false)
  const pendingCloseRef = useRef<(() => void) | null>(null)
  const requestClose = () => {
    if (dirty) {
      pendingCloseRef.current = onClose
      setShowDirtyConfirm(true)
    } else {
      onClose()
    }
  }

  const isCustom = policy?.is_custom ?? false
  const ruleCount = draft.length

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-8" data-testid={testIds.modal}>
      <div className="absolute inset-0 bg-black/50" onClick={requestClose} />
      <div className="relative z-10 flex w-full max-w-3xl flex-col rounded-2xl border border-surface-2 bg-bg-primary shadow-glow-accent max-h-[calc(100vh-4rem)]">

        {/* ----- Header ----- */}
        <div className="flex flex-shrink-0 items-center justify-between border-b border-surface-2 px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold text-text-primary">Custom Token Data</h2>
            <p className="mt-0.5 text-xs text-text-muted">
              {subjectName} · <code className="text-text-secondary">{subjectId}</code>
            </p>
          </div>
          <div className="flex items-center gap-2">
            {extraHeaderBadge}
            {isCustom && (
              <span data-testid={testIds.customBadge} className="inline-flex items-center gap-1 rounded-lg bg-semantic-info/10 px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-semantic-info">
                Custom
              </span>
            )}
            {!isCustom && (
              <span data-testid={testIds.defaultBadge} className="inline-flex items-center gap-1 rounded-lg bg-surface-2 px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-text-muted">
                Default
              </span>
            )}
            <button onClick={requestClose} className="rounded-lg p-1.5 text-text-muted hover:bg-surface-2 hover:text-text-secondary" aria-label="Close">
              <X size={16} />
            </button>
          </div>
        </div>

        {contextStrip}
        {topBanner}

        {/* ----- Scrollable body ----- */}
        <div className="flex-1 overflow-y-auto px-6 py-4">

          {error && (
            <div className="mb-4">
              <Banner variant="error" sticky onDismiss={() => setError(null)} data-testid={testIds.error}>
                {error}
              </Banner>
            </div>
          )}

          {policyLoading && (
            <div className="flex items-center justify-center py-12 text-text-muted">
              <Loader2 size={20} className="animate-spin" />
            </div>
          )}

          {!policyLoading && (
            <div className="rounded-2xl border border-surface-2 bg-nested-panel p-5">

              {/* ----- Token title ----- */}
              <div className="mb-4 flex items-center gap-2">
                <span className="text-lg">🎫</span>
                <h3 className="text-sm font-semibold text-text-primary">Your Token</h3>
              </div>

              {/* ----- Standard fields section ----- */}
              <div className="mb-5">
                <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-text-muted">
                  Standard fields (always included)
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {STANDARD_FIELDS.map(f => (
                    <div
                      key={f.name}
                      className="group flex flex-col rounded-lg border border-surface-2 bg-surface-1 px-2.5 py-1.5"
                      title={f.description}
                    >
                      <span className="font-mono text-[11px] font-semibold text-text-primary">{f.name}</span>
                      <span className="text-[9px] text-text-muted">{f.example}</span>
                    </div>
                  ))}
                </div>
              </div>

              {/* ----- Custom fields section ----- */}
              <div className="mb-4">
                <div className="mb-2 flex items-center justify-between">
                  <div className="flex items-center gap-3">
                    <p className="text-[10px] font-semibold uppercase tracking-wider text-text-muted">
                      Your custom fields
                    </p>
                    {showCounter && testIds.counter && (
                      <span className="text-[10px] font-semibold text-text-muted" data-testid={testIds.counter}>
                        {ruleCount} custom rule{ruleCount !== 1 ? 's' : ''}
                      </span>
                    )}
                  </div>
                  {isCustom && ruleCount > 0 && (
                    <button
                      onClick={handleDeleteAll}
                      disabled={saving}
                      data-testid={testIds.resetBtn}
                      className="flex items-center gap-1 text-[10px] text-text-muted hover:text-semantic-error transition-colors"
                    >
                      <Trash2 size={10} /> Remove all
                    </button>
                  )}
                </div>

                {ruleCount === 0 && formMode === 'closed' ? (
                  <div className="rounded-xl border border-dashed border-surface-2 bg-bg-primary p-6 text-center" data-testid={testIds.emptyState}>
                    <div className="mx-auto mb-2 inline-flex rounded-xl bg-surface-2 p-2">
                      <Sparkles className="h-4 w-4 text-text-muted" />
                    </div>
                    <p className="text-xs font-semibold text-text-primary">No custom fields yet</p>
                    <p className="mt-0.5 text-[10px] text-text-muted">
                      {emptyStateHint}
                    </p>
                    <button
                      onClick={openAddForm}
                      data-testid={testIds.addBtn}
                      className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-gradient-cta px-3 py-1.5 text-[11px] font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02]"
                    >
                      <Plus size={12} /> Add first field
                    </button>
                  </div>
                ) : (
                  <div className="space-y-2" {...(rulesListTestId ? { 'data-testid': rulesListTestId } : {})}>
                    {draft.map((rule, idx) => {
                      const Icon = sources.find(s => s.id === rule.source)?.icon ?? Database
                      const label = sources.find(s => s.id === rule.source)?.label ?? rule.source
                      return (
                        <div
                          key={`rule-${idx}`}
                          className="group rounded-xl border border-surface-2 bg-bg-primary p-3 transition-colors hover:border-surface-3"
                          data-testid={testIds.ruleCard}
                        >
                          <div className="flex items-start gap-3">
                            {/* Icon */}
                            <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-brand-wash text-brand-accent">
                              <Icon size={14} />
                            </div>
                            {/* Content */}
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center gap-2">
                                <code className="font-mono text-[12px] font-semibold text-text-primary" data-testid={testIds.ruleClaimName}>
                                  {rule.claim_name}
                                </code>
                                <span className="text-[9px] text-text-muted">
                                  {label}
                                </span>
                              </div>
                              <p className="mt-0.5 font-mono text-[10px] text-text-secondary truncate">
                                {mockValue(rule)}
                              </p>
                              <div className="mt-1 flex flex-wrap gap-1">
                                {rule.include_in.map(t => (
                                  <span key={t} className="rounded bg-surface-2 px-1.5 py-0.5 text-[9px] font-semibold text-text-secondary">
                                    {TARGET_OPTIONS.find(o => o.id === t)?.label ?? t}
                                  </span>
                                ))}
                                {rule.required_scope && (
                                  <span className="rounded bg-semantic-warning/10 px-1.5 py-0.5 text-[9px] font-semibold text-semantic-warning">
                                    scope: {rule.required_scope}
                                  </span>
                                )}
                              </div>
                            </div>
                            {/* Actions */}
                            <div className="flex shrink-0 gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                              <button
                                onClick={() => openEditForm(idx)}
                                className="rounded-lg p-1.5 text-text-muted hover:bg-surface-2 hover:text-text-secondary"
                                aria-label="Edit field"
                                title="Edit"
                              >
                                <Pencil size={12} />
                              </button>
                              <button
                                onClick={() => removeRule(idx)}
                                data-testid={testIds.ruleRemoveBtn}
                                className="rounded-lg p-1.5 text-text-muted hover:bg-surface-2 hover:text-semantic-error"
                                aria-label="Remove field"
                                title="Remove"
                              >
                                <Trash2 size={12} />
                              </button>
                            </div>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>

              {/* ----- Add field button (when rules exist) ----- */}
              {ruleCount > 0 && formMode === 'closed' && (
                <button
                  onClick={openAddForm}
                  data-testid={testIds.addBtn}
                  className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-dashed border-surface-2 py-2 text-[11px] font-semibold text-text-muted transition-all hover:border-brand-accent/30 hover:text-brand-accent hover:bg-brand-wash-faint"
                >
                  <Plus size={12} /> Add custom field
                </button>
              )}

              {/* ----- Template gallery (manual build alternative) ----- */}
              {formMode === 'closed' && (
                <div className="mt-2">
                  <ClaimTemplatePicker
                    onSelect={applyTemplate}
                    excludeSources={templatePicker?.excludeSources}
                    testPrefix={templatePicker?.testPrefix}
                  />
                </div>
              )}

              {/* ----- Add/Edit form ----- */}
              {formMode !== 'closed' && (
                <div className="mt-3 rounded-xl border border-brand-accent/30 bg-bg-primary p-4 space-y-3">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-brand-accent">
                    {formMode === 'edit' ? 'Edit field' : 'Add custom field'}
                  </p>

                  {/* Field name */}
                  <div>
                    <div className="mb-1 flex items-center gap-1.5">
                      <label className="text-[10px] font-semibold text-text-muted">What do you want to add?</label>
                      <HelpTooltip text="This is the name that will appear in the token. Use a standard name like 'email' or a full URL for custom fields." />
                    </div>
                    <input
                      value={formDraft.claim_name}
                      onChange={e => setFormDraft(r => ({ ...r, claim_name: e.target.value }))}
                      data-testid={testIds.nameInput}
                      placeholder={claimNamePlaceholder}
                      className={cn(
                        'w-full rounded-lg border bg-surface-1 px-2.5 py-1.5 font-mono text-[11px] text-text-primary placeholder:text-text-muted focus:outline-none',
                        statusColor(formStatus),
                      )}
                    />
                    <p className={cn(
                      'mt-1 flex items-center gap-1 text-[10px]',
                      formStatus.kind === 'invalid' || formStatus.kind === 'reserved' ? 'text-semantic-error'
                        : formStatus.kind === 'standard' || formStatus.kind === 'uri' ? 'text-semantic-success'
                        : 'text-text-muted',
                    )} data-testid={testIds.nameStatus}>
                      {formStatus.kind === 'uri' || formStatus.kind === 'standard' || formStatus.kind === 'ok' ? (
                        <CheckCircle2 size={10} />
                      ) : formStatus.kind === 'reserved' || formStatus.kind === 'invalid' ? (
                        <AlertCircle size={10} />
                      ) : null}
                      {formStatus.message}
                    </p>
                  </div>

                  {/* Source */}
                  <div>
                    <div className="mb-1.5 flex items-center gap-1.5">
                      <label className="text-[10px] font-semibold text-text-muted">Where does the data come from?</label>
                      <HelpTooltip text={sourceHelpText} />
                    </div>
                    <div className={cn('grid', sourceGridClassName)}>
                      {sources.map(s => {
                        const active = formDraft.source === s.id
                        const Icon = s.icon
                        return (
                          <button
                            key={s.id}
                            type="button"
                            onClick={() => setFormDraft(r => ({ ...r, source: s.id, source_config: {} }))}
                            data-testid={testIds.source?.(s.id)}
                            className={cn(
                              'flex flex-col items-start gap-1 rounded-lg border p-2 text-left transition-all',
                              active
                                ? 'border-brand-accent bg-brand-wash text-brand-accent'
                                : 'border-surface-2 bg-surface-1 text-text-muted hover:border-surface-3',
                            )}
                          >
                            <Icon size={12} />
                            <span className="text-[10px] font-semibold leading-tight">{s.label}</span>
                          </button>
                        )
                      })}
                    </div>
                  </div>

                  {/* Source config — conditional */}
                  {sourceConfigPickers.map(picker => {
                    if (formDraft.source !== picker.source) return null
                    return (
                      <div key={picker.configKey}>
                        <label className="mb-1 block text-[10px] font-semibold text-text-muted">{picker.label}</label>
                        <select
                          value={(formDraft.source_config[picker.configKey] as string | null | undefined) ?? ''}
                          onChange={e => setFormDraft(r => ({
                            ...r,
                            source_config: { ...r.source_config, [picker.configKey]: e.target.value || null },
                          }))}
                          data-testid={testIds.sourceConfig?.(picker.configKey)}
                          className="w-full rounded-lg border border-surface-2 bg-surface-1 px-2.5 py-1.5 text-[11px] text-text-primary focus:border-brand-accent focus:outline-none"
                        >
                          <option value="">{picker.emptyLabel}</option>
                          {picker.options.map(f => (
                            <option key={f.value} value={f.value}>{f.label} — {f.desc}</option>
                          ))}
                        </select>
                      </div>
                    )
                  })}
                  {formDraft.source === 'static' && (
                    <div>
                      <label className="mb-1 block text-[10px] font-semibold text-text-muted">What value?</label>
                      <input
                        value={formDraft.source_config.value === undefined || formDraft.source_config.value === null ? '' : String(formDraft.source_config.value)}
                        onChange={e => setFormDraft(r => ({ ...r, source_config: { ...r.source_config, value: e.target.value } }))}
                        placeholder='e.g. "production" or 42'
                        data-testid={testIds.sourceConfig?.('static')}
                        className="w-full rounded-lg border border-surface-2 bg-surface-1 px-2.5 py-1.5 text-[11px] text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
                      />
                    </div>
                  )}

                  {/* Send to */}
                  <div>
                    <div className="mb-1.5 flex items-center gap-1.5">
                      <label className="text-[10px] font-semibold text-text-muted">Send to</label>
                      <HelpTooltip text="Which tokens should include this data? Access Token is for API calls, ID Token is for the app, UserInfo is for profile requests." />
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {TARGET_OPTIONS.map(t => {
                        const active = formDraft.include_in.includes(t.id)
                        return (
                          <button
                            key={t.id}
                            type="button"
                            onClick={() => {
                              setFormDraft(r => ({
                                ...r,
                                include_in: r.include_in.includes(t.id)
                                  ? r.include_in.filter(x => x !== t.id)
                                  : [...r.include_in, t.id],
                              }))
                            }}
                            data-testid={testIds.target?.(t.id)}
                            title={t.description}
                            className={cn(
                              'flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[10px] font-semibold transition-all',
                              active
                                ? 'border-brand-accent bg-brand-wash text-brand-accent'
                                : 'border-surface-2 bg-surface-1 text-text-muted hover:border-surface-3',
                            )}
                          >
                            {active && <Check size={10} />}
                            {t.label}
                          </button>
                        )
                      })}
                    </div>
                  </div>

                  {/* Scope */}
                  <div>
                    <div className="mb-1 flex items-center gap-1.5">
                      <label className="text-[10px] font-semibold text-text-muted">Only if scope is approved</label>
                      <HelpTooltip text={scopeHelpText} />
                    </div>
                    <input
                      value={formDraft.required_scope ?? ''}
                      onChange={e => setFormDraft(r => ({ ...r, required_scope: e.target.value || null }))}
                      placeholder={scopePlaceholder}
                      className="w-full rounded-lg border border-surface-2 bg-surface-1 px-2.5 py-1.5 text-[11px] text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
                    />
                  </div>

                  {/* Actions */}
                  <div className="flex items-center justify-end gap-2 border-t border-surface-2 pt-3">
                    <button
                      onClick={closeForm}
                      className="rounded-lg border border-surface-2 px-3 py-1.5 text-[11px] text-text-secondary hover:bg-surface-1"
                    >
                      Cancel
                    </button>
                    <button
                      onClick={submitForm}
                      data-testid={testIds.addConfirmBtn}
                      disabled={formStatus.kind === 'invalid' || formStatus.kind === 'reserved' || formStatus.kind === 'empty'}
                      className="flex items-center gap-1.5 rounded-lg bg-gradient-cta px-3 py-1.5 text-[11px] font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02] btn-cta disabled:hover:scale-100"
                    >
                      {formMode === 'edit' ? <><Check size={11} /> Save changes</> : <><Plus size={11} /> Add field</>}
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        {/* ----- Footer ----- */}
        <div className="flex-shrink-0 border-t border-surface-2">
          {dirty && (
            <div className="border-b border-semantic-warning/20 bg-semantic-warning/5 px-6 py-2">
              <p data-testid={testIds.unsavedBanner} className="flex items-center gap-2 text-[11px] text-semantic-warning">
                <AlertTriangle size={12} />
                You have unsaved changes.
              </p>
            </div>
          )}
          <div className="flex items-center gap-3 p-4">
            <button onClick={requestClose} className="rounded-xl border border-surface-2 px-4 py-2 text-sm text-text-secondary hover:bg-surface-2">
              Close
            </button>
            <div className="flex-1" />
            <button
              onClick={handleRevert}
              data-testid={testIds.revertBtn}
              disabled={!dirty || saving}
              className="rounded-xl border border-surface-2 px-4 py-2 text-sm text-text-secondary hover:bg-surface-2 disabled:opacity-40"
            >
              Revert
            </button>
            <button
              onClick={handleSave}
              disabled={!dirty || saving}
              data-testid={testIds.saveBtn}
              className="flex items-center gap-1.5 rounded-xl bg-gradient-cta px-4 py-2 text-sm font-semibold text-white shadow-glow-accent transition-all hover:scale-[1.02] btn-cta disabled:hover:scale-100"
            >
              {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
              Save changes
            </button>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={showDirtyConfirm}
        title="Unsaved changes"
        message="You have unsaved custom data. Discard them?"
        confirmLabel="Discard"
        cancelLabel="Keep editing"
        variant="danger"
        onConfirm={() => { setShowDirtyConfirm(false); pendingCloseRef.current?.(); pendingCloseRef.current = null }}
        onCancel={() => { setShowDirtyConfirm(false); pendingCloseRef.current = null }}
      />
    </div>
  )
}
