import { PageHeader } from '../components/layout/PageHeader'
import { ConnectedApps } from '../components/profile/ConnectedApps'
import { useDocumentTitle } from '../hooks/useDocumentTitle'

export function ConnectedAppsPage() {
  useDocumentTitle('Connected Apps')
  return (
    <div className="space-y-6">
      <PageHeader
        title="Connected Apps"
        description="Applications and resources you have authorized to access your account."
      />
      <ConnectedApps />
    </div>
  )
}
