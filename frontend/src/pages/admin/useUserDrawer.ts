import { useEffect, useReducer, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../lib/api'
import { useApiQuery } from '../../hooks/useApi'
import { queryKeys } from '../../lib/queryKeys'
import { useDemoMeta } from '../../hooks/useDemoMeta'
import { useAuthStore } from '../../stores/authStore'
import { notify } from '../../stores/toastStore'
import type { AdminUserDetail } from '../../types/user'
import {
  type AdminActionItem,
  type LoginHistoryItem,
  type OAuthConsentItem,
  type PasskeyItem,
  type SecurityEventItem,
  type SessionItem,
} from './UserDrawerTabs'

type EditState = {
  first: string
  last: string
  email: string
  verified: boolean
  scopes: string[]
  phone: string
  avatar_url: string
}

const editReducer = (state: EditState, action: { type: string; value?: unknown; user?: AdminUserDetail }): EditState => {
  switch (action.type) {
    case 'SET_FIRST': return { ...state, first: action.value as string }
    case 'SET_LAST': return { ...state, last: action.value as string }
    case 'SET_EMAIL': return { ...state, email: action.value as string }
    case 'SET_VERIFIED': return { ...state, verified: action.value as boolean }
    case 'SET_PHONE': return { ...state, phone: action.value as string }
    case 'SET_AVATAR': return { ...state, avatar_url: action.value as string }
    case 'ADD_SCOPE': return { ...state, scopes: [...state.scopes, action.value as string] }
    case 'REMOVE_SCOPE': return { ...state, scopes: state.scopes.filter(s => s !== action.value) }
    case 'INIT': {
      const u = action.user
      return {
        first: u?.first_name ?? '',
        last: u?.last_name ?? '',
        email: u?.email ?? '',
        verified: u?.email_verified ?? false,
        scopes: u?.scopes ? [...u.scopes] : [],
        phone: u?.phone ?? '',
        avatar_url: u?.avatar_url ?? '',
      }
    }
    default: return state
  }
}

export function useUserDrawer(userId: string, onClose: () => void, onUserUpdated: () => void) {
  const queryClient = useQueryClient()
  const drawerRef = useRef<HTMLDivElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const previouslyFocusedRef = useRef<HTMLElement | null>(null)
  const [activeTab, setActiveTab] = useState('profile')
  const { meta: demoMeta } = useDemoMeta()

  const { data: user, isLoading } = useApiQuery<AdminUserDetail>(queryKeys.users.detail(userId), `/api/admin/users/${userId}`)
  const { data: keys } = useApiQuery<unknown[]>(queryKeys.apiKeys.user(userId), `/api/admin/users/${userId}/keys`)
  const { data: passkeys } = useApiQuery<PasskeyItem[]>(queryKeys.users.passkeys(userId), `/api/admin/users/${userId}/passkeys/list`)
  const { data: sessionsData, refetch: refetchSessions } = useApiQuery<{ items: SessionItem[]; total: number }>(
    queryKeys.users.sessions(userId), `/api/admin/users/${userId}/sessions`, { enabled: true },
  )
  const { data: loginHistory } = useApiQuery<{ items: LoginHistoryItem[]; total: number }>(
    queryKeys.users.loginHistory(userId), `/api/admin/users/${userId}/login-history`, { enabled: true },
  )
  const { data: securityEvents } = useApiQuery<{ items: SecurityEventItem[]; total: number }>(
    queryKeys.users.securityEvents(userId), `/api/admin/users/${userId}/security-events`, { enabled: true },
  )
  const { data: oauthConsents, refetch: refetchOAuthConsents } = useApiQuery<OAuthConsentItem[]>(
    queryKeys.users.oauthConsents(userId), `/api/admin/users/${userId}/oauth-consents`, { enabled: true },
  )
  const { data: adminActions } = useApiQuery<{ items: AdminActionItem[]; total: number }>(
    queryKeys.users.adminActions(userId), `/api/admin/users/${userId}/admin-actions`, { enabled: true },
  )

  // Close on Escape, trap Tab focus inside drawer, lock body scroll
  useEffect(() => {
    previouslyFocusedRef.current = document.activeElement as HTMLElement | null
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
        return
      }
      if (e.key !== 'Tab') return
      const root = drawerRef.current
      if (!root) return
      const focusables = root.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      )
      if (focusables.length === 0) return
      const first = focusables[0]
      const last = focusables[focusables.length - 1]
      const active = document.activeElement as HTMLElement | null
      if (e.shiftKey && (active === first || !root.contains(active))) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && active === last) {
        e.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    // Defer focus until the close button is mounted
    const focusTimer = window.setTimeout(() => closeButtonRef.current?.focus(), 0)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = prevOverflow
      window.clearTimeout(focusTimer)
      previouslyFocusedRef.current?.focus?.()
    }
  }, [onClose])

  const [revokeSessionId, setRevokeSessionId] = useState<string | null>(null)
  const [backupCodes, setBackupCodes] = useState<string[] | null>(null)
  const [deletePasskeyId, setDeletePasskeyId] = useState<string | null>(null)
  const [showSuspend, setShowSuspend] = useState(false)
  const [suspendHours, setSuspendHours] = useState(24)
  const [suspendError, setSuspendError] = useState<string | null>(null)

  const [edit, dispatch] = useReducer(editReducer, { first: '', last: '', email: '', verified: false, scopes: [], phone: '', avatar_url: '' })
  const [newScope, setNewScope] = useState('')
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  const [showSetPassword, setShowSetPassword] = useState(false)
  const [setPasswordForm, setSetPasswordForm] = useState({ password: '', requireChange: false })
  const [setPasswordError, setSetPasswordError] = useState<string | null>(null)
  const [confirmAction, setConfirmAction] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)

  useEffect(() => { if (user) dispatch({ type: 'INIT', user }) }, [user])

  const addScope = () => {
    const trimmed = newScope.trim()
    if (trimmed && !edit.scopes.includes(trimmed)) {
      dispatch({ type: 'ADD_SCOPE', value: trimmed })
    }
    setNewScope('')
  }

  const removeScope = (scope: string) => {
    dispatch({ type: 'REMOVE_SCOPE', value: scope })
  }

  // Every drawer mutation can append Security Events / Admin Log rows
  // server-side — refresh those tabs together with the detail view so
  // the new rows appear without a full page reload.
  const refreshUserData = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.users.detail(userId) })
    queryClient.invalidateQueries({ queryKey: queryKeys.users.securityEvents(userId) })
    queryClient.invalidateQueries({ queryKey: queryKeys.users.adminActions(userId) })
  }

  const handleSave = async () => {
    setSaving(true); setFormError(null)
    try {
      const payload: Record<string, unknown> = {
        first_name: edit.first || null,
        last_name: edit.last || null,
        email_verified: edit.verified,
        scopes: edit.scopes,
      }
      if (edit.email !== user?.email) payload.email = edit.email || null
      if (edit.phone !== (user?.phone ?? '')) payload.phone = edit.phone || null
      if (edit.avatar_url !== (user?.avatar_url ?? '')) payload.avatar_url = edit.avatar_url || null
      await api.put(`/api/admin/users/${userId}`, payload)
      notify.success('User updated.')
      refreshUserData()
      queryClient.invalidateQueries({ queryKey: queryKeys.users.adminPrefix })
      onUserUpdated()
    } catch (e) {
      setFormError(e instanceof Error ? e.message : 'Failed to save')
    } finally {
      setSaving(false)
    }
  }

  const handleSetPassword = async () => {
    setSaving(true); setSetPasswordError(null)
    try {
      await api.post(`/api/admin/users/${userId}/set-password`, setPasswordForm)
      setShowSetPassword(false)
      setSetPasswordForm({ password: '', requireChange: false })
      setSetPasswordError(null)
      notify.success('Password set successfully.')
      refreshUserData()
    } catch (e) {
      setSetPasswordError(e instanceof Error ? e.message : 'Failed to set password')
    } finally {
      setSaving(false)
    }
  }

  const handleConfirmAction = async () => {
    if (!confirmAction || confirming) return
    setFormError(null)
    setConfirming(true)
    try {
      if (confirmAction === 'revoke-all-sessions') {
        await api.post(`/api/admin/users/${userId}/sessions/revoke-all`)
        const currentUser = useAuthStore.getState().user
        if (currentUser && currentUser.id === userId) {
          useAuthStore.getState().logout()
          window.location.assign('/auth/login')
          return
        }
      } else if (confirmAction === 'regenerate-backup-codes') {
        const resp = await api.post<{ backup_codes: string[] }>(`/api/admin/users/${userId}/regenerate-backup-codes`)
        setBackupCodes(resp.backup_codes)
      } else if (confirmAction === 'unsuspend') {
        await api.post(`/api/admin/users/${userId}/unsuspend`)
      } else {
        await api.post(`/api/admin/users/${userId}/${confirmAction}`)
      }
      notify.success(getActionSuccessMessage(confirmAction))
      refreshUserData()
      queryClient.invalidateQueries({ queryKey: queryKeys.users.adminPrefix })
      queryClient.invalidateQueries({ queryKey: queryKeys.users.sessions(userId) })
      onUserUpdated()
    } catch (e) {
      setFormError(e instanceof Error ? e.message : 'Action failed')
    } finally {
      setConfirmAction(null)
      setConfirming(false)
    }
  }

  const handleRevokeSession = async () => {
    if (!revokeSessionId) return
    try {
      await api.post(`/api/admin/tokens/refresh/${revokeSessionId}/revoke`)
      setRevokeSessionId(null)
      notify.success('Session revoked.')
      refetchSessions()
      queryClient.invalidateQueries({ queryKey: queryKeys.users.sessions(userId) })
      queryClient.invalidateQueries({ queryKey: queryKeys.users.securityEvents(userId) })
      queryClient.invalidateQueries({ queryKey: queryKeys.users.adminActions(userId) })
    } catch (e) {
      notify.error(e instanceof Error ? e.message : 'Failed to revoke session')
    }
  }

  const handleRevokeConsent = async (consentId: string) => {
    try {
      await api.post(`/api/admin/oauth-consents/${consentId}/revoke`)
      notify.success('Consent revoked.')
      refetchOAuthConsents()
      refreshUserData()
    } catch (e) {
      notify.error(e instanceof Error ? e.message : 'Failed to revoke consent')
    }
  }

  const handleSuspend = async () => {
    setSaving(true); setSuspendError(null)
    try {
      await api.post(`/api/admin/users/${userId}/suspend`, { duration_hours: suspendHours })
      setShowSuspend(false)
      setSuspendError(null)
      notify.success('User suspended.')
      refreshUserData()
      queryClient.invalidateQueries({ queryKey: queryKeys.users.adminPrefix })
      onUserUpdated()
    } catch (e) {
      setSuspendError(e instanceof Error ? e.message : 'Failed to suspend')
    } finally {
      setSaving(false)
    }
  }

  const handleExport = async () => {
    try {
      const data = await api.get<Record<string, unknown>>(`/api/admin/users/${userId}/export`)
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `user-${user?.email ?? userId}-export.json`
      a.click()
      URL.revokeObjectURL(url)
      notify.success('User data exported.')
    } catch (e) {
      notify.error(e instanceof Error ? e.message : 'Failed to export')
    }
  }

  const handleDeletePasskey = async () => {
    if (!deletePasskeyId) return
    try {
      await api.delete(`/api/admin/users/${userId}/passkeys/${deletePasskeyId}`)
      setDeletePasskeyId(null)
      notify.success('Passkey removed.')
      queryClient.invalidateQueries({ queryKey: queryKeys.users.passkeys(userId) })
      refreshUserData()
    } catch (e) {
      notify.error(e instanceof Error ? e.message : 'Failed to delete passkey')
    }
  }

  function getActionSuccessMessage(action: string): string {
    const messages: Record<string, string> = {
      'send-password-reset': 'Password reset email sent.',
      'expire-password': 'Password expired successfully.',
      'unlock': 'Account unlocked successfully.',
      'reset-failed-attempts': 'Failed attempts reset.',
      'revoke-all-sessions': 'All sessions revoked.',
      'disable-mfa': 'MFA disabled.',
      'reset-mfa': 'MFA reset.',
      'regenerate-backup-codes': 'Backup codes regenerated.',
      'unsuspend': 'Suspension removed.',
    }
    return messages[action] || 'Action completed.'
  }

  function getActionTitle(action: string): string {
    const titles: Record<string, string> = {
      'send-password-reset': 'Send Password Reset',
      'expire-password': 'Expire Password',
      'unlock': 'Unlock Account',
      'reset-failed-attempts': 'Reset Failed Attempts',
      'revoke-all-sessions': 'Revoke All Sessions',
      'disable-mfa': 'Disable MFA',
      'reset-mfa': 'Reset MFA',
      'regenerate-backup-codes': 'Regenerate Backup Codes',
      'unsuspend': 'Remove Suspension',
    }
    return titles[action] || ''
  }

  function getActionMessage(action: string): string {
    const messages: Record<string, string> = {
      'send-password-reset': 'Send a password reset email to this user?',
      'expire-password': 'Force this user to change their password on next login?',
      'unlock': 'Unlock this account and reset failed login attempts?',
      'reset-failed-attempts': 'Reset the failed login counter without unlocking the account?',
      'revoke-all-sessions': 'Revoke all active sessions for this user? They will be logged out of all devices.',
      'disable-mfa': 'Disable MFA for this user? They will need to re-enroll to use MFA again.',
      'reset-mfa': 'Reset MFA and delete backup codes for this user?',
      'regenerate-backup-codes': 'Replace existing backup codes with new ones? Old codes will stop working.',
      'unsuspend': 'Remove suspension for this user? They will be able to log in again.',
    }
    return messages[action] || ''
  }

  const isLocked = user?.locked_until ? new Date(user.locked_until) > new Date() : false
  const isSuspended = user?.suspended_until ? new Date(user.suspended_until) > new Date() : false

  const initials = `${user?.first_name?.[0] ?? ''}${user?.last_name?.[0] ?? ''}`.toUpperCase() || '?'

  return {
    queryClient,
    drawerRef,
    closeButtonRef,
    activeTab, setActiveTab,
    demoMeta,
    user, isLoading, keys, passkeys, sessionsData, loginHistory, securityEvents, oauthConsents, adminActions,
    revokeSessionId, setRevokeSessionId,
    backupCodes, setBackupCodes,
    deletePasskeyId, setDeletePasskeyId,
    showSuspend, setShowSuspend,
    suspendHours, setSuspendHours,
    suspendError, setSuspendError,
    edit, dispatch,
    newScope, setNewScope,
    saving,
    formError, setFormError,
    showSetPassword, setShowSetPassword,
    setPasswordForm, setSetPasswordForm,
    setPasswordError, setSetPasswordError,
    confirmAction, setConfirmAction,
    confirming,
    addScope, removeScope,
    refreshUserData,
    handleSave, handleSetPassword, handleConfirmAction, handleRevokeSession,
    handleRevokeConsent,
    handleSuspend, handleExport, handleDeletePasskey,
    getActionTitle, getActionMessage,
    isLocked, isSuspended, initials,
  }
}

export type UserDrawerModel = ReturnType<typeof useUserDrawer>
