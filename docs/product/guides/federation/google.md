# Google OIDC Integration

## Overview

Google is the most widely available OIDC provider and the perfect way to test AuthGlow federation.
Once configured, users can sign in with their Google account ("Sign in with Google") alongside email/password and other providers.

AuthGlow uses the standard OIDC Authorization Code flow. No Google-specific libraries needed.

- **Google OIDC documentation**: [OpenID Connect on Google](https://developers.google.com/identity/openid-connect/openid-connect)
- **Google API Console**: [console.cloud.google.com](https://console.cloud.google.com/)

## Prerequisites

### 1. Create a Google Cloud Project

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project or select an existing one
3. Go to **APIs & Services** → **Credentials**

### 2. Configure the OAuth Consent Screen

Before creating credentials, configure the consent screen:

1. Go to **APIs & Services** → **OAuth consent screen**
2. Choose **External** (unless you're using Google Workspace)
3. Fill in:
   - **App name**: your application name
   - **User support email**: your email
   - **Developer contact email**: your email
4. Click **Add or Remove Scopes** and add:
   - `openid`
   - `.../auth/userinfo.email`
   - `.../auth/userinfo.profile`
5. Click **Save and Continue**
6. Add your email as a test user (required for External type)
7. Click **Save and Continue**

### 3. Create OAuth 2.0 Credentials

1. Go to **APIs & Services** → **Credentials**
2. Click **Create Credentials** → **OAuth client ID**
3. Choose **Web application**
4. Set **Name**: `AuthGlow`
5. Under **Authorized redirect URIs**, add the static AuthGlow callback URI:
   ```
   http://localhost:8000/api/federation/callback
   ```
   For production, add your actual domain (matching `BASE_URL`):
   ```
   https://auth.example.com/api/federation/callback
   ```
   Do **not** append `?provider_id=...`: the callback URI is the same for every
   provider. AuthGlow identifies the provider from the signed `state` JWT
   generated at `/api/federation/login/{provider_id}` (the optional
   `provider_id` query parameter on the callback is only validated against
   that state if present).
6. Click **Create**
7. Copy the **Client ID** and **Client Secret**

## Configuration in AuthGlow

### Via Admin UI

1. Go to **Admin** → **Federation** (`/admin/federation`)
2. Click **"Add Provider"**
3. Fill in the fields:

| Field | Value |
|---|---|
| Label | `Google` |
| Description | `Sign in with Google` |
| Issuer URL | `https://accounts.google.com` |
| Client ID | Your Google Client ID |
| Client Secret | Your Google Client Secret |
| Scopes | `openid profile email` |
| Icon URI | `https://www.google.com/favicon.ico` |

4. Click **Save**
5. The provider is created **enabled** by default and appears on the login
   pages for the `dashboard` and `oauth2` contexts. Use the power icon on the
   provider row to disable or re-enable it.

### Via API

Creating a provider requires an admin token with the `clients.manage`
permission (`POST /api/federation/providers`, 30 requests/minute):

```bash
curl -X POST http://localhost:8000/api/federation/providers \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <admin-token>" \
  -d '{
    "label": "Google",
    "description": "Sign in with Google",
    "issuer": "https://accounts.google.com",
    "client_id": "your-google-client-id.apps.googleusercontent.com",
    "client_secret": "GOCSPX-your-secret",
    "scopes": ["openid", "profile", "email"],
    "icon_uri": "https://www.google.com/favicon.ico"
  }'
```

Defaults applied when omitted: `enabled: true`, `scopes:
["openid", "profile", "email"]`, `visible_contexts: ["dashboard", "oauth2"]`,
and `claims_mapping` `{sub: external_id, email: email, name: name,
given_name: given_name, family_name: family_name, picture: picture}`.
The response never includes `client_secret`.

Admin management endpoints: `GET /api/federation/admin/providers`,
`GET|PUT|DELETE /api/federation/admin/providers/{provider_id}`, and
`PATCH /api/federation/admin/providers/{provider_id}/toggle`.

### Verify Discovery

Google's OIDC discovery should return a valid configuration:

```bash
curl https://accounts.google.com/.well-known/openid-configuration | jq .
```

Expected response includes:
- `authorization_endpoint`: `https://accounts.google.com/o/oauth2/v2/auth`
- `token_endpoint`: `https://oauth2.googleapis.com/token`
- `userinfo_endpoint`: `https://openidconnect.googleapis.com/v1/userinfo`
- `issuer`: `https://accounts.google.com`

### Redirect URI

AuthGlow builds the callback URI from its `BASE_URL` setting:

```
{BASE_URL}/api/federation/callback
```

It is identical for every provider — there is **no** `?provider_id=...`
query string to register. Make sure `BASE_URL` is the exact public origin
Google redirects to (`http://localhost:8000` locally, `https://auth.example.com`
in production) and that the resulting callback URI is listed in Google Cloud
Console under **Authorized redirect URIs**. You can add multiple redirect URIs
(development, staging, production) in Google Cloud Console; select the right
AuthGlow `BASE_URL` per environment.

## Authentication Flow

```
1. User lands on /auth/login or /oauth2/authorize
   → Sees "or continue with" section with the Google button

2. User clicks "Google"
   → Browser calls GET {BASE_URL}/api/federation/login/{provider_id}
     → redirected to https://accounts.google.com/o/oauth2/v2/auth
       ?response_type=code
       &client_id=...
       &redirect_uri={BASE_URL}/api/federation/callback
       &scope=openid+profile+email
       &state={signed JWT state embedding provider_id, nonce, oauth2 context}
       &nonce={random}

3. User signs in with Google
   (or is already signed in → instant redirect)

4. Google redirects back to AuthGlow:
   GET /api/federation/callback?code={code}&state={signed state}

5. AuthGlow verifies the signed state (and provider_id binding if the query
   parameter is also present) and exchanges the code for tokens:
   POST https://oauth2.googleapis.com/token
   → receives access_token, id_token

6. AuthGlow fetches userinfo:
   GET https://openidconnect.googleapis.com/v1/userinfo
   → receives: sub, email, name, given_name, family_name, picture, email_verified

7. AuthGlow maps claims to the local user using `claims_mapping`:
   - sub → external_id (canonical identity key `(provider_id, external_id)`)
   - email → email
   - name → name
   - given_name → given_name (stored as first_name)
   - family_name → family_name (stored as last_name)
   - picture → picture
   → Creates the user or links to an existing account. Auto-linking by email
     only happens when the IdP asserts `email_verified`; otherwise the user
     gets a 403 asking them to sign in with existing credentials first.

8. AuthGlow issues its own tokens and completes the login/authorization flow
```

## Claims Mapping

Google returns these standard claims via the userinfo endpoint:

| Google Claim | Default mapped field (`claims_mapping`) | Applied to user | Notes |
|---|---|---|---|
| `sub` | `external_id` | identity link `(provider_id, external_id)` | Unique Google account identifier |
| `email` | `email` | `email` | Google asserts `email_verified`; required for auto-linking to an existing local account |
| `name` | `name` | fallback for `first_name` when `given_name` is absent | Full display name |
| `given_name` | `given_name` | `first_name` | First name |
| `family_name` | `family_name` | `last_name` | Last name |
| `picture` | `picture` | — | Profile picture URL (mapped claim; not copied onto the user record) |
| `hd` | — | — | Google Workspace domain (if applicable); not mapped by default |

The default mapping is correct for Google — no customization needed. You can
override `claims_mapping` per provider (object of `idp_claim -> local_field`)
to map additional or renamed claims. Profile updates (`given_name`/`name` →
`first_name`, `family_name` → `last_name`) are applied on every subsequent
login.

## Test Users

When using the **External** consent screen type, only **test users** you explicitly add can sign in:

1. Go to **APIs & Services** → **OAuth consent screen** → **Test users**
2. Click **Add Users** and add your email
3. These are the only accounts that can authenticate until you publish the app

To go to production, click **Publish App** under the OAuth consent screen. Google requires app verification for production use.

## Important Notes

- **Redirect URI is static**: `{BASE_URL}/api/federation/callback` — no
  `?provider_id=` query. The provider is resolved from the signed `state` JWT
  issued by `GET /api/federation/login/{provider_id}`; if a `provider_id`
  query parameter is also supplied it must match the state claim, otherwise
  the callback returns `400 State provider does not match request`.
- **`BASE_URL` must match Google's redirect URI exactly** — AuthGlow builds
  the callback URI from `BASE_URL`, not from the request `Host` header.
- **Email verification before account linking**: AuthGlow links a federated
  identity to an existing local account with the same email only when the
  IdP asserts `email_verified: true` (in userinfo or the `id_token`). New
  federated users are created with `email_verified: true`.
- **Google does not support `offline_access` in the same way**: AuthGlow
  requests the provider's configured scopes; the default OIDC flow does not
  send `access_type=offline`. Add the provider scopes you need (for example
  `openid profile email`) and see Google's documentation if you need Google
  refresh tokens for API access.
- **Provider state**: new providers are enabled by default and visible in
  both the `dashboard` and `oauth2` login contexts (`visible_contexts`).
  Public endpoints (`GET /api/federation/providers`,
  `GET /api/federation/login/{provider_id}`) are rate-limited (120/min and
  20/min respectively); the callback is limited to 30/min.
- **Rate limits**: Google has quota limits. For production, monitor your usage in Google Cloud Console.

## Testing with Playground

1. Configure an OAuth client in **Admin** → **OAuth Clients** with `authorization_code` grant type
2. In the **OAuth Playground** (`/admin/playground`), select "Authorization Code Flow"
3. Enter `client_id`, `redirect_uri`, and scopes
4. At the "Authorize" step, click "Open in Browser" → the login+consent page shows the "Google" button

## References

- [Google OIDC Documentation](https://developers.google.com/identity/openid-connect/openid-connect)
- [Google Identity Platform](https://developers.google.com/identity)
- [Google API Console](https://console.cloud.google.com/)
- [OAuth 2.0 for Web Server Applications](https://developers.google.com/identity/protocols/oauth2/web-server)
- [Google Branding Guidelines](https://developers.google.com/identity/branding-guidelines) — for the "Sign in with Google" button