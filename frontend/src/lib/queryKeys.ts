/**
 * Single source of truth for TanStack Query keys.
 *
 * Keys are grouped by resource and the exact string values are kept stable:
 * they are what `invalidateQueries` matches, so changing one silently breaks
 * cross-page refresh. Add new keys here, never inline at the call site.
 */

export const queryKeys = {
  apiKeys: {
    mine: ['my-keys'],
    adminPrefix: ['admin-keys'],
    admin: (search: string) => ['admin-keys', search],
    dashboard: ['my-dash-keys'],
    userPrefix: ['user-keys'],
    user: (userId: string) => ['user-keys', userId],
    adminDetail: (keyId: string) => ['admin-api-key', keyId],
    previewList: ['admin-keys-preview'],
    claimPolicyPrefix: ['claim-policy-api-key'],
  },
  users: {
    detail: (userId: string) => ['user-detail', userId],
    passkeys: (userId: string) => ['user-passkeys', userId],
    sessions: (userId: string) => ['user-sessions', userId],
    loginHistory: (userId: string) => ['user-login-history', userId],
    securityEvents: (userId: string) => ['user-security-events', userId],
    oauthConsents: (userId: string) => ['user-oauth-consents', userId],
    adminActions: (userId: string) => ['user-admin-actions', userId],
    adminPrefix: ['admin-users'],
    admin: (search: string, page: string, status: string, mfa: string, verified: string) =>
      ['admin-users', search, page, status, mfa, verified],
    rolesPicker: ['admin-roles-picker'],
  },
  rbac: {
    roles: ['admin-roles'],
    permissions: ['admin-permissions'],
    userRoles: (userId: string) => ['user-roles', userId],
    userRolesDrawer: (userId: string) => ['user-roles-drawer', userId],
  },
  oauthClients: {
    list: ['admin-oauth-clients'],
    claimPolicyPrefix: ['claim-policy'],
  },
  resourceServers: {
    list: ['admin-resource-servers'],
    grants: (resourceServerId: string) => ['resource-server-grants', resourceServerId],
    introspectionClientCandidates: ['resource-server-introspection-clients'],
  },
  claimPolicies: {
    preview: (kind: string, subjectId: string) => ['claim-policy-preview', kind, subjectId],
    templates: ['claim-templates'],
  },
  sessions: {
    mine: ['my-sessions'],
    token: ['my-token'],
    dashboard: ['my-dash-sessions'],
    admin: ['admin-sessions'],
  },
  consents: {
    mine: ['my-consents'],
  },
  profile: {
    me: ['profile-me'],
    full: ['profile-full-v2'],
  },
  security: {
    mfaStatus: ['mfa-status'],
    trustedDevices: ['mfa-trusted-devices'],
    passkeys: ['passkeys'],
  },
  dashboard: {
    stats: ['dash-stats-v2'],
  },
  admin: {
    stats: ['admin-stats-v2'],
    recentUsers: ['admin-recent-users'],
    consents: (search: string, resource = '') => ['admin-consents', search, resource],
    deviceAuths: (status: string) => ['admin-device-auths', status],
    passwordResets: ['admin-password-resets'],
    resetStats: ['admin-reset-stats'],
    rateLimits: ['admin-rate-limits'],
    rateLimitsStatus: ['admin-rate-limits-status'],
    settings: ['admin-settings'],
    federation: ['federation', 'admin'],
    jwkKeys: ['admin-jwk-keys'],
    jwksStatus: ['jwks-status'],
    webhooks: ['admin-webhooks'],
    webhookDeliveries: (webhookId: string) => ['webhook-deliveries', webhookId],
    webhookDeliveriesPrefix: ['webhook-deliveries'],
    myDeviceAuths: ['my-device-auths'],
  },
}
