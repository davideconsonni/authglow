import { useEffect, useId, useState } from 'react'
import { useResourceServers } from '../../hooks/useResourceServers'
import type { ResourceServer } from '../../types/resourceServer'

const CUSTOM_OPTION = '__custom__'

interface ResourceServerPickerProps {
  /** Selected canonical resource URI, or '' for legacy (no resource). */
  value: string
  onChange: (value: string) => void
  /** Preloaded list (optional); when omitted the picker loads it. */
  servers?: ResourceServer[]
  label?: string
  testId?: string
  /** When provided, renders a "Use suggested scopes" action for the server. */
  onApplySuggestedScopes?: (scopes: string) => void
}

function suggestedScopes(server: ResourceServer): string {
  return (server.allowed_scopes ?? []).map((scope) => scope.name).filter(Boolean).join(' ')
}

export function ResourceServerPicker({
  value,
  onChange,
  servers: serversProp,
  label = 'Resource Server (optional)',
  testId = 'resource-server-picker',
  onApplySuggestedScopes,
}: ResourceServerPickerProps) {
  const selectId = useId()
  const customId = useId()
  const { servers: loadedServers, loading } = useResourceServers(serversProp === undefined)
  const servers = serversProp ?? loadedServers
  const [customMode, setCustomMode] = useState(false)

  // A persisted value that is not a registered Resource Server URI is custom.
  // Wait for the registry list before deciding so a persisted server URI does
  // not flash the custom input while the list loads.
  useEffect(() => {
    if (!value) return
    if (serversProp === undefined && loading) return
    const isRegistered = servers.some((server) => server.resource_uri === value)
    if (isRegistered) {
      setCustomMode(false)
    } else if (value.trim()) {
      setCustomMode(true)
    }
  }, [servers, value, loading, serversProp])

  const selectedServer = servers.find((server) => server.resource_uri === value)
  const selectedScopes = selectedServer ? suggestedScopes(selectedServer) : ''
  const selectValue = customMode ? CUSTOM_OPTION : value

  const handleSelect = (next: string) => {
    if (next === CUSTOM_OPTION) {
      setCustomMode(true)
      onChange('')
      return
    }
    setCustomMode(false)
    onChange(next)
  }

  return (
    <div className="space-y-2">
      <div>
        <label
          htmlFor={selectId}
          className="block mb-1 text-xs font-medium text-text-muted"
        >
          {label}
        </label>
        <select
          id={selectId}
          aria-label={label}
          data-testid={testId}
          value={selectValue}
          onChange={(event) => handleSelect(event.target.value)}
          className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 text-sm text-text-primary focus:border-brand-accent focus:outline-none"
        >
          <option value="">No resource — legacy mode</option>
          {servers.map((server) => (
            <option key={server.resource_server_id} value={server.resource_uri}>
              {server.name} — {server.resource_uri}
            </option>
          ))}
          <option value={CUSTOM_OPTION}>Custom URI (negative testing)</option>
        </select>
      </div>

      {customMode && (
        <div>
          <label
            htmlFor={customId}
            className="block mb-1 text-xs font-medium text-text-muted"
          >
            Custom resource URI
          </label>
          <input
            id={customId}
            aria-label="Custom resource URI"
            data-testid="resource-custom-uri"
            value={value}
            onChange={(event) => onChange(event.target.value)}
            placeholder="https://api.example.com/mcp"
            className="w-full rounded-xl border border-surface-2 bg-surface-1 py-2.5 px-3 font-mono text-sm text-text-primary placeholder:text-text-muted focus:border-brand-accent focus:outline-none"
          />
          <p className="mt-1 text-xs text-text-muted">
            Arbitrary URI for negative testing — the authorization server rejects unknown or
            invalid targets with <code className="font-mono">invalid_target</code>.
          </p>
        </div>
      )}

      {selectedServer && (
        <div
          data-testid="resource-server-suggestions"
          className="rounded-xl border border-surface-2 bg-surface-2/50 px-3 py-2 text-xs text-text-secondary space-y-1"
        >
          <p>
            Canonical URI:{' '}
            <code className="font-mono text-text-primary">{selectedServer.resource_uri}</code>
          </p>
          <p>
            Suggested scopes:{' '}
            <span data-testid="resource-suggested-scopes" className="font-mono">
              {selectedScopes || 'none'}
            </span>
          </p>
          {onApplySuggestedScopes && selectedScopes && (
            <button
              type="button"
              data-testid="resource-apply-scopes"
              onClick={() => onApplySuggestedScopes(selectedScopes)}
              className="rounded-lg bg-brand-wash px-2.5 py-1 text-xs font-medium text-brand-accent hover:bg-brand-wash-faint"
            >
              Use suggested scopes
            </button>
          )}
        </div>
      )}
      {customMode && value && !selectedServer && (
        <p data-testid="resource-custom-context" className="text-xs text-text-muted">
          Custom resource URI (not a registered Resource Server):{' '}
          <code className="font-mono text-text-secondary">{value}</code>
        </p>
      )}
    </div>
  )
}
