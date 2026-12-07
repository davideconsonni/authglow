export const NEUTRAL_CSS = `
.authglow-authorize {
  position: relative;
  --radius: var(--brand-radius, 14px);
  --font-family: var(--brand-font, 'Inter', 'Segoe UI', 'Roboto', sans-serif);
  --bg-page: var(--color-bg-primary);
  --bg-surface: var(--brand-surface, var(--color-surface-1));
  --text-primary: var(--color-text-primary);
  --text-secondary: var(--color-text-secondary);
  --text-muted: var(--color-text-muted);
  --border-color: var(--color-surface-2);
  --brand-color: var(--brand-primary, var(--color-brand-accent));
  --brand-hover: color-mix(in srgb, var(--brand-color) 84%, #000);
  --brand-fg: var(--brand-text, #FFFFFF);
  --brand-shadow: color-mix(in srgb, var(--brand-color) 25%, transparent);
  --error-color: var(--color-semantic-error);
  --error-bg: color-mix(in srgb, var(--color-semantic-error) 8%, transparent);
  --ring-color: color-mix(in srgb, var(--brand-color) 20%, transparent);
  --transition: 150ms ease;
  display: flex;
  min-height: 100vh;
  align-items: center;
  justify-content: center;
  background: var(--bg-page);
  padding: 2rem;
  font-family: var(--font-family);
  color: var(--text-primary);
}
.authglow-authorize * { box-sizing: border-box; }
.authglow-authorize .login-card {
  width: 100%;
  max-width: 28rem;
}
.authglow-authorize .login-logo-area {
  text-align: center;
  margin-bottom: 1.5rem;
}
.authglow-authorize .login-logo-img {
  height: 64px;
  width: 64px;
  border-radius: 12px;
  object-fit: contain;
  background: var(--bg-surface);
  border: 1px solid var(--border-color);
  display: inline-block;
}
.authglow-authorize .login-logo-icon {
  display: inline-flex;
  height: 56px;
  width: 56px;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius);
  background: color-mix(in srgb, var(--brand-color) 8%, transparent);
  border: 1px solid color-mix(in srgb, var(--brand-color) 16%, transparent);
  color: var(--brand-color);
}
.authglow-authorize .login-title {
  font-size: 1.25rem;
  font-weight: 700;
  color: var(--text-primary);
  text-align: center;
}
.authglow-authorize .login-subtitle {
  margin-top: 0.5rem;
  font-size: 0.875rem;
  color: var(--text-muted);
  text-align: center;
}
.authglow-authorize .login-app-name {
  color: var(--brand-color);
  font-weight: 600;
}
.authglow-authorize .login-app-desc {
  margin-top: 0.25rem;
  font-size: 0.75rem;
  color: var(--text-muted);
  text-align: center;
}
.authglow-authorize .login-error {
  margin-bottom: 1rem;
  padding: 0.75rem 1rem;
  border-radius: var(--radius);
  border: 1px solid color-mix(in srgb, var(--error-color) 30%, transparent);
  background: var(--error-bg);
  color: var(--error-color);
  font-size: 0.875rem;
}
.authglow-authorize .login-form-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-color);
  border-radius: var(--radius);
  padding: 1.5rem;
  margin-bottom: 1rem;
}
.authglow-authorize .login-field {
  margin-bottom: 1rem;
}
.authglow-authorize .login-field:last-child { margin-bottom: 0; }
.authglow-authorize .login-label {
  display: block;
  margin-bottom: 0.375rem;
  font-size: 0.75rem;
  font-weight: 500;
  color: var(--text-secondary);
}
.authglow-authorize .login-input {
  width: 100%;
  padding: 0.625rem 1rem;
  border-radius: var(--radius);
  border: 1px solid var(--border-color);
  background: var(--bg-page);
  color: var(--text-primary);
  font-size: 0.875rem;
  font-family: var(--font-family);
  transition: border-color var(--transition), box-shadow var(--transition);
}
.authglow-authorize .login-input::placeholder { color: var(--text-muted); }
.authglow-authorize .login-input:focus {
  outline: none;
  border-color: var(--brand-color);
  box-shadow: 0 0 0 2px var(--ring-color);
}
.authglow-authorize .login-btn {
  display: flex;
  width: 100%;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  padding: 0.75rem 1rem;
  border-radius: var(--radius);
  border: none;
  background: var(--brand-color);
  color: var(--brand-fg);
  font-size: 0.875rem;
  font-weight: 600;
  font-family: var(--font-family);
  cursor: pointer;
  transition: all var(--transition);
  box-shadow: 0 2px 8px var(--brand-shadow);
}
.authglow-authorize .login-btn:hover { background: var(--brand-hover); transform: scale(1.02); }
.authglow-authorize .login-btn:active { transform: scale(0.98); }
.authglow-authorize .login-btn:disabled { cursor: not-allowed; opacity: 0.5; transform: none; }
.authglow-authorize .login-error-block {
  background: var(--bg-surface);
  border: 1px solid var(--border-color);
  border-radius: var(--radius);
  padding: 1.5rem;
  text-align: center;
}
.authglow-authorize .login-error-block p { color: var(--error-color); font-size: 0.875rem; }
.authglow-authorize .login-spinner {
  display: flex;
  min-height: 100vh;
  align-items: center;
  justify-content: center;
}
.authglow-authorize .login-spin {
  animation: authglow-spin 1s linear infinite;
  width: 32px;
  height: 32px;
  color: var(--brand-color);
}
@keyframes authglow-spin { to { transform: rotate(360deg); } }
`
