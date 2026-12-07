import { KeyRound, RefreshCw, Sparkles, Trash2 } from 'lucide-react'

/**
 * The set of destructive admin actions that require a server-issued
 * safeword. The dialog uses ``purpose`` to compute the right URL
 * paths and to pick the right copy + icon.
 *
 * - ``secret``         rotate OAuth client secret
 * - ``jwt_key``        rotate OAuth client JWT signing key
 * - ``api_key_delete`` permanently delete an API key
 * - ``api_key_rotate`` regenerate the plaintext secret for an API key
 * - ``jwk_rotate``     rotate the global JWT signing keyring
 * - ``account_deactivate`` deactivate the caller's own account
 */
export type RotateSecretPurpose =
  | 'secret'
  | 'jwt_key'
  | 'api_key_delete'
  | 'api_key_rotate'
  | 'jwk_rotate'
  | 'account_deactivate'

export type Phase = 'confirm' | 'safeword' | 'error'

export interface Challenge {
  challengeId: string
  word: string
  expiresAt: string
}

export interface PurposeCopy {
  title: string
  confirmMessage: string
  safewordTitle: string
  safewordHelper: string
  rotateLabel: string
  generateLabel: string
  rotatingLabel: string
  /** Icon component class — drawn next to the title. */
  Icon: typeof KeyRound
  /** URL for the POST that issues a challenge. */
  challengePath: (targetId: string) => string
  /** URL for the destructive POST that consumes the challenge. */
  actionPath: (targetId: string) => string
  /**
   * Body shape for the destructive call. Returns ``null`` for
   * DELETE requests — those send the body via ``request()``
   * because Starlette's TestClient ``delete()`` does not accept
   * a JSON body. In production the runtime supports DELETE
   * with body, but we route through ``request()`` to keep the
   * frontend API uniform.
   */
  actionMethod: 'POST' | 'DELETE'
  /** Field name in the success response (e.g. ``new_client_secret``). */
  successField: string | null
}

export const COPY: Record<RotateSecretPurpose, PurposeCopy> = {
  secret: {
    title: 'Rotate client secret?',
    confirmMessage:
      'The current secret will be invalidated immediately. Any application using this client will stop working until you distribute the new secret. This action cannot be undone.',
    safewordTitle: 'Type the safeword to confirm',
    safewordHelper:
      'Copy the safeword below and type it back exactly to authorize the rotation. The challenge expires in 60 seconds.',
    rotateLabel: 'Rotate secret',
    generateLabel: 'Generate safeword',
    rotatingLabel: 'Rotating…',
    Icon: KeyRound,
    challengePath: (id) => `/api/oauth-clients/${id}/rotate-secret/challenge`,
    actionPath: (id) => `/api/oauth-clients/${id}/rotate-secret`,
    actionMethod: 'POST',
    successField: 'new_client_secret',
  },
  jwt_key: {
    title: 'Rotate JWT signing key?',
    confirmMessage:
      'The current JWT signing key will be invalidated immediately. Any application authenticating with client_secret_jwt will fail until it is reconfigured with the new key. This action cannot be undone.',
    safewordTitle: 'Type the safeword to confirm',
    safewordHelper:
      'Copy the safeword below and type it back exactly to authorize the rotation. The challenge expires in 60 seconds.',
    rotateLabel: 'Rotate JWT key',
    generateLabel: 'Generate safeword',
    rotatingLabel: 'Rotating…',
    Icon: Sparkles,
    challengePath: (id) => `/api/oauth-clients/${id}/rotate-jwt-key/challenge`,
    actionPath: (id) => `/api/oauth-clients/${id}/rotate-jwt-key`,
    actionMethod: 'POST',
    successField: 'new_client_secret',
  },
  api_key_delete: {
    title: 'Delete API key?',
    confirmMessage:
      'The API key will be permanently removed. Any service using it will lose access immediately. This action cannot be undone — consider deactivating the key first if you might want to restore it later.',
    safewordTitle: 'Type the safeword to confirm',
    safewordHelper:
      'Copy the safeword below and type it back exactly to authorize the deletion. The challenge expires in 60 seconds.',
    rotateLabel: 'Delete key',
    generateLabel: 'Generate safeword',
    rotatingLabel: 'Deleting…',
    Icon: Trash2,
    challengePath: (id) => `/api/keys/${id}/delete/challenge`,
    actionPath: (id) => `/api/keys/${id}`,
    actionMethod: 'DELETE',
    successField: null,
  },
  api_key_rotate: {
    title: 'Regenerate API key secret?',
    confirmMessage:
      'The current secret will be invalidated immediately. Any service using this key will lose access until it is reconfigured with the new secret. The new secret is shown once. The key keeps its name, scopes, and identifier — only the credential material changes.',
    safewordTitle: 'Type the safeword to confirm',
    safewordHelper:
      'Copy the safeword below and type it back exactly to authorize the regeneration. The challenge expires in 60 seconds.',
    rotateLabel: 'Regenerate secret',
    generateLabel: 'Generate safeword',
    rotatingLabel: 'Regenerating…',
    Icon: KeyRound,
    challengePath: (id) => `/api/keys/${id}/rotate/challenge`,
    actionPath: (id) => `/api/keys/${id}/rotate`,
    actionMethod: 'POST',
    // The backend includes the new plaintext key in this field.
    successField: 'api_key',
  },
  jwk_rotate: {
    title: 'Rotate JWT signing keyring?',
    confirmMessage:
      'A new active signing key will be generated. The previous key will continue to verify tokens for a short verifying window, then become invalid. All clients that cache the JWKS will pick up the new key on their next refresh. This action cannot be undone.',
    safewordTitle: 'Type the safeword to confirm',
    safewordHelper:
      'Copy the safeword below and type it back exactly to authorize the rotation. The challenge expires in 60 seconds.',
    rotateLabel: 'Rotate keyring',
    generateLabel: 'Generate safeword',
    rotatingLabel: 'Rotating…',
    Icon: RefreshCw,
    // JWK rotation is global: there is no per-id target. The
    // component still passes a non-null targetId so the URL
    // template works uniformly.
    challengePath: () => `/api/admin/jwk-keys/rotate/challenge`,
    actionPath: () => `/api/admin/jwk-keys/rotate`,
    actionMethod: 'POST',
    successField: 'new_kid',
  },
  account_deactivate: {
    title: 'Deactivate your account?',
    confirmMessage:
      'Your account will be disabled immediately and you will be signed out on all devices. You can reactivate it later by signing in again — an administrator can also reactivate it for you.',
    safewordTitle: 'Type the safeword to confirm',
    safewordHelper:
      'Copy the safeword below and type it back exactly to authorize the deactivation. The challenge expires in 60 seconds.',
    rotateLabel: 'Deactivate account',
    generateLabel: 'Generate safeword',
    rotatingLabel: 'Deactivating…',
    Icon: RefreshCw,
    // Self-deactivation is bound to the caller: there is no per-id
    // target. The component still passes a non-null targetId so the
    // URL template works uniformly.
    challengePath: () => `/api/profile/me/deactivate/challenge`,
    actionPath: () => `/api/profile/me/deactivate`,
    actionMethod: 'POST',
    successField: null,
  },
}
