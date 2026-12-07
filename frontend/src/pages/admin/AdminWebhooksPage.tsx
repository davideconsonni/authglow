import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Plus, Webhook as WebhookIcon } from 'lucide-react'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { Button } from '../../components/ui/Button'
import { Loader } from '../../components/ui/Loader'
import { ConfirmDialog } from '../../components/shared/ConfirmDialog'
import { PageHeader } from '../../components/layout/PageHeader'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { notify } from '../../stores/toastStore'
import { WebhookCreateForm } from './WebhookCreateForm'
import { WebhookList } from './WebhookList'
import { WebhookSecretReveal } from './WebhookSecretReveal'
import { validateWebhookUrl, type WebhookEndpointRow } from './webhookTypes'


export function AdminWebhooksPage() {
  useDocumentTitle('Webhooks')
  const queryClient = useQueryClient()

  const { data: webhooks, isLoading } = useApiQuery<WebhookEndpointRow[]>(
    queryKeys.admin.webhooks,
    '/api/admin/webhooks',
  )

  const [showCreate, setShowCreate] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [createUrl, setCreateUrl] = useState('https://')
  const [createEvents, setCreateEvents] = useState<string[]>([])
  const [createInsecure, setCreateInsecure] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [urlTouched, setUrlTouched] = useState(false)
  const [creating, setCreating] = useState(false)

  const [secretReveal, setSecretReveal] = useState<string | null>(null)
  const [rotateId, setRotateId] = useState<string | null>(null)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const [testingId, setTestingId] = useState<string | null>(null)
  const [logOpenId, setLogOpenId] = useState<string | null>(null)

  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.webhooks }),
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.webhookDeliveriesPrefix }),
    ])

  // Live validation drives the Save button; the inline alert appears only
  // once the field has been touched (or a save was attempted) so the form
  // doesn't open shouting about its own default placeholder value.
  const urlError = validateWebhookUrl(createUrl, createInsecure)

  const resetFormState = () => {
    setCreateInsecure(false)
    setFormError(null)
    setUrlTouched(false)
  }

  // ----- Create -----
  const toggleEvent = (t: string) =>
    setCreateEvents((prev) =>
      prev.includes(t) ? prev.filter((e) => e !== t) : [...prev, t],
    )

  const openCreateForm = () => {
    setEditingId(null)
    setCreateUrl('https://')
    setCreateEvents([])
    resetFormState()
    setShowCreate(true)
  }

  const openEditForm = (wh: WebhookEndpointRow) => {
    setEditingId(wh.id)
    setCreateUrl(wh.url)
    setCreateEvents([...wh.events])
    setCreateInsecure(wh.insecure)
    setFormError(null)
    setUrlTouched(false)
    setShowCreate(true)
  }

  const closeForm = () => {
    setShowCreate(false)
    setEditingId(null)
    resetFormState()
  }

  const handleCreate = async () => {
    if (creating) return
    const validationError = validateWebhookUrl(createUrl, createInsecure)
    if (validationError || createEvents.length === 0) {
      setFormError(validationError ?? 'Seleziona almeno un evento.')
      return
    }
    setCreating(true)
    try {
      let res: WebhookEndpointRow & { secret?: string }
      if (editingId) {
        // PATCH: url + events + insecure; il flag `active` si gestisce dal toggle di riga.
        res = await api.patch<WebhookEndpointRow>(
          `/api/admin/webhooks/${editingId}`,
          { url: createUrl.trim(), events: createEvents, insecure: createInsecure },
        ) as WebhookEndpointRow & { secret?: string }
      } else {
        res = await api.post<WebhookEndpointRow & { secret: string }>(
          '/api/admin/webhooks',
          { url: createUrl.trim(), events: createEvents, insecure: createInsecure },
        )
      }
      if (!editingId && res.secret) {
        setSecretReveal(res.secret)
      } else {
        notify.success(editingId ? 'Webhook updated.' : 'Webhook created.')
      }
      closeForm()
      await refresh()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to save webhook')
    } finally {
      setCreating(false)
    }
  }

  // ----- Row actions -----
  const handleToggleActive = async (wh: WebhookEndpointRow) => {
    try {
      await api.patch(`/api/admin/webhooks/${wh.id}`, { active: !wh.active })
      notify.success(wh.active ? 'Webhook disabled.' : 'Webhook enabled.')
      await refresh()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed')
    }
  }

  const handleRotate = async () => {
    if (!rotateId) return
    try {
      const res = await api.post<{ secret: string }>(
        `/api/admin/webhooks/${rotateId}/rotate-secret`,
      )
      setRotateId(null)
      setSecretReveal(res.secret)
      await refresh()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to rotate secret')
    }
  }

  const handleDelete = async () => {
    if (!deleteId) return
    try {
      await api.delete(`/api/admin/webhooks/${deleteId}`)
      setDeleteId(null)
      if (logOpenId === deleteId) setLogOpenId(null)
      notify.success('Webhook deleted.')
      await refresh()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Failed to delete webhook')
    }
  }

  const handleTest = async (id: string) => {
    setTestingId(id)
    try {
      const res = await api.post<{ delivered: boolean; attempts: { status_code: number | null; error: string | null }[] }>(
        `/api/admin/webhooks/${id}/test`,
      )
      if (res.delivered) {
        notify.success('Test event delivered.')
      } else {
        const last = res.attempts[res.attempts.length - 1]
        notify.error(`Not delivered — ${last?.error ?? last?.status_code ?? 'unknown error'}`)
      }
      setLogOpenId(id)
      await refresh()
    } catch (err: unknown) {
      notify.error(err instanceof Error ? err.message : 'Test failed')
    } finally {
      setTestingId(null)
    }
  }

  return (
    <div>
      <PageHeader
        title="Webhooks"
        description="Receive signed IdP events on your own endpoints."
        actions={
          <Button icon={<Plus size={16} />} onClick={openCreateForm} data-testid="webhooks-create-btn">
            New webhook
          </Button>
        }
      />

      {showCreate && (
        <WebhookCreateForm
          createUrl={createUrl}
          setCreateUrl={setCreateUrl}
          createInsecure={createInsecure}
          setCreateInsecure={setCreateInsecure}
          createEvents={createEvents}
          toggleEvent={toggleEvent}
          urlError={urlError}
          urlTouched={urlTouched}
          setUrlTouched={setUrlTouched}
          formError={formError}
          setFormError={setFormError}
          editingId={editingId}
          creating={creating}
          onCreate={handleCreate}
          onClose={closeForm}
        />
      )}


      {isLoading ? (
        <Loader size="md" className="py-8" />
      ) : !webhooks || webhooks.length === 0 ? (
        <div className="rounded-2xl border border-surface-2 bg-surface-1 p-12 text-center">
          <WebhookIcon className="mx-auto h-8 w-8 text-text-muted" />
          <h3 className="mt-3 text-sm font-semibold text-text-primary">No webhooks yet</h3>
          <p className="mt-1 text-xs text-text-muted">Register an endpoint to start receiving signed events.</p>
        </div>
      ) : (
        <WebhookList
          webhooks={webhooks}
          testingId={testingId}
          logOpenId={logOpenId}
          setLogOpenId={setLogOpenId}
          onTest={handleTest}
          onEdit={openEditForm}
          onRotate={setRotateId}
          onToggleActive={handleToggleActive}
          onDelete={setDeleteId}
        />
      )}


      {secretReveal && (
        <WebhookSecretReveal secret={secretReveal} onClose={() => setSecretReveal(null)} />
      )}


      <ConfirmDialog
        open={!!rotateId}
        title="Rotate Signing Secret"
        message="The old secret stops working IMMEDIATELY: update your endpoint's verification at the same time."
        confirmLabel="Rotate now"
        variant="danger"
        onConfirm={handleRotate}
        onCancel={() => setRotateId(null)}
      />

      <ConfirmDialog
        open={!!deleteId}
        title="Delete Webhook"
        message="The endpoint will stop receiving events and its delivery log will be removed."
        confirmLabel="Delete"
        variant="danger"
        onConfirm={handleDelete}
        onCancel={() => setDeleteId(null)}
      />
    </div>
  )
}

