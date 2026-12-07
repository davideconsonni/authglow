import { useState } from 'react'
import { PageHeader } from '../../components/layout/PageHeader'
import { Button } from '../../components/ui/Button'
import { useDocumentTitle } from '../../hooks/useDocumentTitle'
import { RbacPermissionsTab } from './RbacPermissionsTab'
import { RbacRolesTab } from './RbacRolesTab'
import { RbacUserRoleAssignments } from './RbacUserRoleAssignments'

export function AdminRbacPage() {
  useDocumentTitle('RBAC')
  const [tab, setTab] = useState<'roles' | 'permissions'>('roles')

  return (
    <div>
      <PageHeader title="Role-Based Access Control" description="Manage roles, permissions, and user assignments." />

      <div className="mb-6 flex gap-2">
        {(['roles', 'permissions'] as const).map((t) => (
          <Button
            key={t}
            variant="ghost"
            onClick={() => setTab(t)}
            className={`rounded-xl px-4 py-2 text-sm font-medium capitalize ${
              tab === t
                ? 'bg-brand-accent text-white hover:bg-brand-accent hover:text-white'
                : 'bg-surface-2 text-text-secondary hover:bg-surface-3'
            }`}
          >
            {t}
          </Button>
        ))}
      </div>

      {tab === 'roles' ? <RbacRolesTab /> : <RbacPermissionsTab />}

      <div className="mt-12">
        <RbacUserRoleAssignments />
      </div>
    </div>
  )
}
