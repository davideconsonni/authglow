import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { ResourceServer } from '../types/resourceServer'

/**
 * Load the registered Resource Servers for the playground picker.
 * `enabled=false` skips the request when the caller already has the list.
 */
export function useResourceServers(enabled = true): {
  servers: ResourceServer[]
  loading: boolean
} {
  const [servers, setServers] = useState<ResourceServer[]>([])
  const [loading, setLoading] = useState(enabled)

  useEffect(() => {
    if (!enabled) {
      setLoading(false)
      return
    }
    let cancelled = false
    setLoading(true)
    Promise.resolve(api.get<ResourceServer[]>('/api/resource-servers'))
      .then((data) => {
        if (!cancelled) setServers(Array.isArray(data) ? data : [])
      })
      .catch(() => {
        if (!cancelled) setServers([])
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [enabled])

  return { servers, loading }
}
