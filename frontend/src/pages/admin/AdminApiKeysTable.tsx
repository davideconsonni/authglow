import { Ban, Key, Pencil, RefreshCw, RotateCcw, Trash2 } from 'lucide-react'
import { formatDateTime } from '../../lib/utils'
import { IconButton } from '../../components/ui/IconButton'
import type { ApiKeyData } from './adminApiKeyTypes'

interface AdminApiKeysTableProps {
  keys: ApiKeyData[]
  onEdit: (key: ApiKeyData) => void
  onClaims: (key: ApiKeyData) => void
  onRevoke: (keyId: string) => void
  onRestore: (keyId: string) => void
  onRotate: (key: ApiKeyData) => void
  onDelete: (key: ApiKeyData) => void
}

export function AdminApiKeysTable({
  keys,
  onEdit,
  onClaims,
  onRevoke,
  onRestore,
  onRotate,
  onDelete,
}: AdminApiKeysTableProps) {
  return (
    <div className="rounded-2xl border border-surface-2 bg-surface-1 overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-surface-2">
          <tr>
            <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">User</th>
            <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Name</th>
            <th className="px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Prefix</th>
            <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Scopes</th>
            <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">IP Restriction</th>
            <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Created</th>
            <th className="hidden md:table-cell px-6 py-3 text-left text-xs font-medium text-text-muted uppercase">Expires</th>
            <th className="px-6 py-3" />
          </tr>
        </thead>
        <tbody className="divide-y divide-surface-2">
          {keys.map((k, i) => (
            <tr key={k.key_id || `key-${i}`} className={`hover:bg-surface-2/50 ${!k.is_active ? 'opacity-50' : ''}`}>
              <td className="px-6 py-3 text-sm text-text-primary">{k.user_email}</td>
              <td className="px-6 py-3 text-sm text-text-secondary">
                <div>{k.name}</div>
                {k.description && (
                  <p
                    className="mt-0.5 max-w-md truncate text-xs text-text-muted"
                    title={k.description}
                    data-testid="key-description-display"
                  >
                    {k.description}
                  </p>
                )}
              </td>
              <td className="px-6 py-3">
                <code className="text-xs font-mono text-text-secondary">{k.key_prefix}</code>
              </td>
              <td className="hidden md:table-cell px-6 py-3">
                <div className="flex flex-wrap gap-1">
                  {k.scopes?.map((s, si) => (
                    <span
                      key={`${s}-${si}`}
                      className="rounded-lg bg-surface-2 px-2 py-0.5 text-xs text-text-secondary"
                    >
                      {s}
                    </span>
                  ))}
                </div>
              </td>
              <td className="hidden md:table-cell px-6 py-3" data-testid="key-ips-display">
                {k.allowed_ips && k.allowed_ips.length > 0 ? (
                  <span
                    className="rounded-lg bg-brand-wash px-2 py-0.5 text-xs text-brand-accent"
                    title={k.allowed_ips.join(', ')}
                  >
                    {k.allowed_ips[0]}{k.allowed_ips.length > 1 ? ` +${k.allowed_ips.length - 1}` : ''}
                  </span>
                ) : (
                  <span className="text-xs text-text-muted">—</span>
                )}
              </td>
              <td className="hidden md:table-cell px-6 py-3 text-sm text-text-muted">{formatDateTime(k.created_at)}</td>
              <td className="hidden md:table-cell px-6 py-3 text-sm text-text-muted">
                {k.expires_at ? formatDateTime(k.expires_at) : 'Never'}
              </td>
              <td className="px-6 py-3">
                <div className="flex gap-2">
                  <IconButton
                    variant="ghost"
                    onClick={() => onEdit(k)}
                    data-testid="key-edit-btn"
                    className="hover:bg-transparent hover:text-text-secondary"
                    title="Edit key"
                    aria-label="Edit key"
                  >
                    <Pencil size={14} />
                  </IconButton>
                  <IconButton
                    variant="ghost"
                    onClick={() => onClaims(k)}
                    data-testid="open-claims-btn"
                    className="hover:bg-transparent hover:text-brand-accent"
                    title="Token Claims (customize JWT claims)"
                    aria-label="Token claims"
                  >
                    <Key size={14} />
                  </IconButton>
                  {k.is_active ? (
                    <IconButton
                      variant="warning"
                      onClick={() => onRevoke(k.key_id)}
                      className="hover:bg-transparent"
                      title="Deactivate key (reversible)"
                      aria-label="Deactivate key"
                    >
                      <Ban size={14} />
                    </IconButton>
                  ) : (
                    <IconButton
                      variant="ghost"
                      onClick={() => onRestore(k.key_id)}
                      className="hover:bg-transparent hover:text-semantic-success"
                      title="Reactivate key"
                      aria-label="Reactivate key"
                    >
                      <RotateCcw size={14} />
                    </IconButton>
                  )}
                  <IconButton
                    variant="ghost"
                    onClick={() => onRotate(k)}
                    className="hover:bg-transparent hover:text-brand-accent"
                    title="Rotate secret (regenerates the credential)"
                    aria-label="Rotate secret"
                    data-testid="rotate-key-btn"
                  >
                    <RefreshCw size={14} />
                  </IconButton>
                  <IconButton
                    variant="danger"
                    onClick={() => onDelete(k)}
                    className="hover:bg-transparent"
                    title="Delete key permanently (irreversible)"
                    aria-label="Delete key"
                  >
                    <Trash2 size={14} />
                  </IconButton>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
