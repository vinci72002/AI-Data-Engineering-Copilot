import { useEffect, useState } from 'react'

export function useSessionDraft<T>(key: string, fallback: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const saved = sessionStorage.getItem(key)
      return saved === null ? fallback : JSON.parse(saved) as T
    } catch {
      return fallback
    }
  })

  useEffect(() => {
    try {
      if (value === undefined) sessionStorage.removeItem(key)
      else sessionStorage.setItem(key, JSON.stringify(value))
    } catch {
      // The form remains usable when browser storage is unavailable.
    }
  }, [key, value])

  return [value, setValue] as const
}
