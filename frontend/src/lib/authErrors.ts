const DEFAULT_ERROR = "We couldn't complete sign-in. Please try again."

/**
 * Convert an error from an auth request into plain, actionable copy for the
 * person signing in. Raw server/browser messages never reach the screen.
 */
export function formatAuthError(error: unknown, fallback: string = DEFAULT_ERROR): string {
  const message = error instanceof Error ? error.message : String(error ?? '')
  const lower = message.toLowerCase()

  if (lower.includes('untrusted') || lower.includes('origin')) {
    return "Sign-in is unavailable because this server's public URL is misconfigured. Contact your administrator."
  }
  if (lower.includes('invalid credentials') || lower.includes('invalid email or password')) {
    return 'Invalid email or password.'
  }
  if (lower.includes('locked')) {
    return 'Account is temporarily locked. Try again later.'
  }
  if (lower.includes('rate limit') || lower.includes('too many')) {
    return 'Too many attempts. Please wait a moment and try again.'
  }
  if (lower.includes('network') || lower.includes('fetch') || lower.includes('failed to fetch')) {
    return "We couldn't reach the server. Check your connection and try again."
  }
  return fallback
}
