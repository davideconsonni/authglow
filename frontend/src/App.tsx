import { lazy, Suspense, useState, useEffect, useRef } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AppShell } from './components/layout/AppShell'
import { LoadingState } from './components/shared/LoadingState'
import { ROUTES } from './lib/constants'
import { useAuth } from './hooks/useAuth'
import { useAuthStore } from './stores/authStore'
import { useTheme } from './hooks/useTheme'
import { CommandPalette } from './components/admin/CommandPalette'
import { api } from './lib/api'

import { LoginPage } from './pages/auth/LoginPage'
import { RegisterPage } from './pages/auth/RegisterPage'
import { ForgotPasswordPage } from './pages/auth/ForgotPasswordPage'
import { ResetPasswordPage } from './pages/auth/ResetPasswordPage'
import { EmailVerifiedPage } from './pages/auth/EmailVerifiedPage'
import { OAuthAuthorizePage } from './pages/OAuthAuthorizePage'
import { PlaygroundOAuthCallbackPage } from './pages/admin/PlaygroundOAuthCallbackPage'
import { DeviceVerificationPage } from './pages/DeviceVerificationPage'
import { MFAVerifyPage } from './pages/auth/MFAVerifyPage'
import { OAuthCallbackPage } from './pages/auth/OAuthCallbackPage'
import { ForceChangePasswordPage } from './pages/auth/ForceChangePasswordPage'
import { DashboardPage } from './pages/DashboardPage'
import { ProfilePage } from './pages/ProfilePage'
import { SessionsPage } from './pages/SessionsPage'
import { ApiKeysPage } from './pages/ApiKeysPage'
import { DeviceAuthorizationsPage } from './pages/DeviceAuthorizationsPage'
import { SetupPage } from './pages/SetupPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { ToastContainer } from './components/shared/Toast'

const SecurityPage = lazy(() =>
  import('./pages/SecurityPage').then((m) => ({ default: m.SecurityPage })),
)

const ConnectedAppsPage = lazy(() =>
  import('./pages/ConnectedAppsPage').then((m) => ({ default: m.ConnectedAppsPage })),
)

const AdminDashboardPage = lazy(() =>
  import('./pages/admin/AdminDashboardPage').then((m) => ({ default: m.AdminDashboardPage })),
)
const AdminUsersPage = lazy(() =>
  import('./pages/admin/AdminUsersPage').then((m) => ({ default: m.AdminUsersPage })),
)
const AdminOAuthClientsPage = lazy(() =>
  import('./pages/admin/AdminOAuthClientsPage').then((m) => ({ default: m.AdminOAuthClientsPage })),
)
const AdminResourceServersPage = lazy(() =>
  import('./pages/admin/AdminResourceServersPage').then((m) => ({ default: m.AdminResourceServersPage })),
)
const AdminSessionsPage = lazy(() =>
  import('./pages/admin/AdminSessionsPage').then((m) => ({ default: m.AdminSessionsPage })),
)
const AdminConsentsPage = lazy(() =>
  import('./pages/admin/AdminConsentsPage').then((m) => ({ default: m.AdminConsentsPage })),
)
const AdminApiKeysPage = lazy(() =>
  import('./pages/admin/AdminApiKeysPage').then((m) => ({ default: m.AdminApiKeysPage })),
)
const AdminRbacPage = lazy(() =>
  import('./pages/admin/AdminRbacPage').then((m) => ({ default: m.AdminRbacPage })),
)
const AdminJwkKeysPage = lazy(() =>
  import('./pages/admin/AdminJwkKeysPage').then((m) => ({ default: m.AdminJwkKeysPage })),
)
const AdminPasswordResetsPage = lazy(() =>
  import('./pages/admin/AdminPasswordResetsPage').then((m) => ({ default: m.AdminPasswordResetsPage })),
)
const AdminPlaygroundPage = lazy(() =>
  import('./pages/admin/AdminPlaygroundPage').then((m) => ({ default: m.AdminPlaygroundPage })),
)
const AdminFederationPage = lazy(() =>
  import('./pages/admin/AdminFederationPage').then((m) => ({ default: m.AdminFederationPage })),
)
const AdminDeviceAuthsPage = lazy(() =>
  import('./pages/admin/AdminDeviceAuthsPage').then((m) => ({ default: m.AdminDeviceAuthsPage })),
)
const DeviceAuthNewTool = lazy(() =>
  import('./pages/admin/DeviceAuthNewTool').then((m) => ({ default: m.DeviceAuthNewTool })),
)
const AdminSettingsPage = lazy(() =>
  import('./pages/admin/AdminSettingsPage').then((m) => ({ default: m.AdminSettingsPage })),
)
const AdminRateLimitsPage = lazy(() =>
  import('./pages/admin/AdminRateLimitsPage').then((m) => ({ default: m.AdminRateLimitsPage })),
)
const AdminWebhooksPage = lazy(() =>
  import('./pages/admin/AdminWebhooksPage').then((m) => ({ default: m.AdminWebhooksPage })),
)

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 1000 * 60 * 5, retry: 1 },
  },
})

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { isAuthenticated } = useAuth()
  const hydrated = useAuthStore((s) => s._hydrated)
  const probed = useRef(false)
  const [probing, setProbing] = useState(true)

  useEffect(() => {
    const handler = () => {
      useAuthStore.getState().setAuthenticated(false)
    }
    window.addEventListener('auth:session-expired', handler)
    return () => window.removeEventListener('auth:session-expired', handler)
  }, [])

  useEffect(() => {
    const broadcast = 'BroadcastChannel' in window ? new BroadcastChannel('authglow-auth') : null
    const invalidate = () => useAuthStore.getState().setAuthenticated(false)
    const onStorage = (event: StorageEvent) => {
      if (event.key === 'auth-state-event' && event.newValue) invalidate()
    }
    broadcast?.addEventListener('message', invalidate)
    window.addEventListener('storage', onStorage)
    const revalidate = () => useAuthStore.getState().fetchCurrentUser()
    window.addEventListener('focus', revalidate)
    document.addEventListener('visibilitychange', revalidate)
    return () => {
      broadcast?.removeEventListener('message', invalidate)
      broadcast?.close()
      window.removeEventListener('storage', onStorage)
      window.removeEventListener('focus', revalidate)
      document.removeEventListener('visibilitychange', revalidate)
    }
  }, [])

  useEffect(() => {
    if (!hydrated || probed.current) return
    probed.current = true
    // Always verify the session with the server, even when isAuthenticated is
    // true from the persisted store. The persisted value can be stale (e.g.,
    // access/refresh cookies expired) and the first protected query would
    // 401, triggering an immediate kick-out. One roundtrip on mount is
    // cheaper than the UX of being silently logged out.
    setProbing(true)
    useAuthStore.getState().fetchCurrentUser()
      .finally(() => setProbing(false))
  }, [hydrated])

  if (!hydrated || probing) return <LoadingState />
  if (!isAuthenticated) return <Navigate to={ROUTES.AUTH.LOGIN} replace />
  return <>{children}</>
}

function GuestRoute({ children }: { children: React.ReactNode }) {
  const { isAuthenticated } = useAuth()
  const hydrated = useAuthStore((s) => s._hydrated)
  if (!hydrated) return <LoadingState />
  if (isAuthenticated) return <Navigate to={ROUTES.DASHBOARD} replace />
  return <>{children}</>
}

function SetupGuard({ children }: { children: React.ReactNode }) {
  const location = useLocation()
  const checked = useRef(false)
  const [setupStatus, setSetupStatus] = useState<{ loading: boolean; needsSetup: boolean }>({
    loading: true,
    needsSetup: false,
  })

  useEffect(() => {
    if (location.pathname === ROUTES.SETUP) {
      setSetupStatus({ loading: false, needsSetup: false })
      return
    }
    if (checked.current) return
    checked.current = true
    api.get<{ needs_setup: boolean }>('/api/setup/check')
      .then((data) => setSetupStatus({ loading: false, needsSetup: data.needs_setup }))
      .catch(() => setSetupStatus({ loading: false, needsSetup: false }))
  }, [location.pathname])

  if (location.pathname === ROUTES.SETUP) return <>{children}</>
  if (setupStatus.loading) return <LoadingState />
  if (setupStatus.needsSetup) return <Navigate to={ROUTES.SETUP} replace />
  return <>{children}</>
}

function LazyFallback() {
  return <LoadingState />
}

function PageTransition({ children }: { children: React.ReactNode }) {
  return <div className="animate-fade-in">{children}</div>
}

/** Eagerly-loaded page wrapped in the standard transition. */
function Page({ children }: { children: React.ReactNode }) {
  return <PageTransition>{children}</PageTransition>
}

/** Lazily-loaded page wrapped in the standard transition + Suspense. */
function LazyPage({ children }: { children: React.ReactNode }) {
  return (
    <PageTransition>
      <Suspense fallback={<LazyFallback />}>{children}</Suspense>
    </PageTransition>
  )
}

function ThemeInitializer({ children }: { children: React.ReactNode }) {
  useTheme()
  return <>{children}</>
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <ThemeInitializer>
        <SetupGuard>
        <Routes>
          <Route path={ROUTES.AUTH.LOGIN} element={<GuestRoute><LoginPage /></GuestRoute>} />
          <Route path={ROUTES.AUTH.REGISTER} element={<GuestRoute><RegisterPage /></GuestRoute>} />
          <Route path={ROUTES.AUTH.FORGOT_PASSWORD} element={<GuestRoute><ForgotPasswordPage /></GuestRoute>} />
          <Route path={ROUTES.AUTH.RESET_PASSWORD} element={<GuestRoute><ResetPasswordPage /></GuestRoute>} />
          <Route path={ROUTES.AUTH.MFA_VERIFY} element={<MFAVerifyPage />} />
          <Route path={ROUTES.AUTH.CALLBACK} element={<OAuthCallbackPage />} />
          <Route path={ROUTES.AUTH.VERIFY_EMAIL} element={<EmailVerifiedPage />} />
          <Route
            path={ROUTES.AUTH.PASSWORD_EXPIRED}
            element={
              <GuestRoute>
                <ForceChangePasswordPage />
              </GuestRoute>
            }
          />
          <Route path={ROUTES.OAUTH_AUTHORIZE} element={<OAuthAuthorizePage />} />
          <Route path={ROUTES.OAUTH_DEVICE_VERIFY} element={<DeviceVerificationPage />} />
          <Route path={ROUTES.SETUP} element={<SetupPage />} />

          <Route element={<ProtectedRoute><AppShell /></ProtectedRoute>}>
            <Route path={ROUTES.DASHBOARD} element={<Page><DashboardPage /></Page>} />
            <Route path={ROUTES.PROFILE} element={<Page><ProfilePage /></Page>} />
            <Route path={ROUTES.SECURITY} element={<LazyPage><SecurityPage /></LazyPage>} />
            <Route path={ROUTES.SESSIONS} element={<Page><SessionsPage /></Page>} />
            <Route path={ROUTES.API_KEYS} element={<Page><ApiKeysPage /></Page>} />
            <Route path={ROUTES.DEVICE_AUTHORIZATIONS} element={<Page><DeviceAuthorizationsPage /></Page>} />
            <Route path={ROUTES.CONNECTED_APPS} element={<LazyPage><ConnectedAppsPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.DASHBOARD} element={<LazyPage><AdminDashboardPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.USERS} element={<LazyPage><AdminUsersPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.OAUTH_CLIENTS} element={<LazyPage><AdminOAuthClientsPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.RESOURCE_SERVERS} element={<LazyPage><AdminResourceServersPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.SESSIONS} element={<LazyPage><AdminSessionsPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.CONSENTS} element={<LazyPage><AdminConsentsPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.API_KEYS} element={<LazyPage><AdminApiKeysPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.RBAC} element={<LazyPage><AdminRbacPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.JWK_KEYS} element={<LazyPage><AdminJwkKeysPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.PASSWORD_RESETS} element={<LazyPage><AdminPasswordResetsPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.PLAYGROUND} element={<LazyPage><AdminPlaygroundPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.PLAYGROUND_OAUTH_CALLBACK} element={<Page><PlaygroundOAuthCallbackPage /></Page>} />
            <Route path={ROUTES.ADMIN.FEDERATION} element={<LazyPage><AdminFederationPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.SETTINGS} element={<LazyPage><AdminSettingsPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.RATE_LIMITS} element={<LazyPage><AdminRateLimitsPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.WEBHOOKS} element={<LazyPage><AdminWebhooksPage /></LazyPage>} />
            <Route path={ROUTES.ADMIN.DEVICE_AUTHORIZATIONS_NEW} element={<LazyPage><DeviceAuthNewTool /></LazyPage>} />
            <Route path={ROUTES.ADMIN.DEVICE_AUTHORIZATIONS} element={<LazyPage><AdminDeviceAuthsPage /></LazyPage>} />
          </Route>

          <Route path="/" element={<Navigate to={ROUTES.DASHBOARD} replace />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
        <CommandPalette />
        </SetupGuard>
        <ToastContainer />
        </ThemeInitializer>
      </BrowserRouter>
    </QueryClientProvider>
  )
}

export default App
