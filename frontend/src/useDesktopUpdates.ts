import { useCallback, useEffect, useRef, useState } from 'react'
import { apiFetch } from './api/client'

export type UpdateResult = {
  current_version: string
  latest_version: string
  update_available: boolean
  sha256: string | null
}

type Installation = { status: 'started' | 'finished' | 'failed' }

const CHECK_INTERVAL = 6 * 60 * 60 * 1000

export function useDesktopUpdates(enabled: boolean) {
  const [result, setResult] = useState<UpdateResult | null>(null)
  const [version, setVersion] = useState('')
  const [checking, setChecking] = useState(false)
  const [checkError, setCheckError] = useState<string | null>(null)
  const [installation, setInstallation] = useState<'idle' | 'downloading' | 'started' | 'finished'>('idle')
  const [installError, setInstallError] = useState<string | null>(null)
  const checkingRef = useRef(false)

  const check = useCallback(async () => {
    if (checkingRef.current) return
    checkingRef.current = true
    setChecking(true)
    setCheckError(null)
    try {
      const data = await apiFetch<UpdateResult>('/desktop/updates')
      setVersion(data.current_version)
      setResult(data)
    } catch (error) {
      setCheckError(error instanceof Error ? error.message : 'Не удалось проверить обновления')
      setResult(null)
    } finally {
      checkingRef.current = false
      setChecking(false)
    }
  }, [])

  useEffect(() => {
    if (!enabled) return
    void check()
    const timer = window.setInterval(check, CHECK_INTERVAL)
    void apiFetch<{ version: string }>('/version')
      .then((data) => setVersion(data.version))
      .catch(() => {})
    return () => window.clearInterval(timer)
  }, [enabled, check])

  const install = async (confirmed: UpdateResult) => {
    setInstallation('downloading')
    setInstallError(null)
    try {
      await apiFetch('/desktop/updates/install', {
        method: 'POST',
        body: JSON.stringify({ version: confirmed.latest_version, sha256: confirmed.sha256 }),
      })
      setInstallation('started')
    } catch (error) {
      setInstallError(error instanceof Error ? error.message : 'Не удалось установить обновление')
      setInstallation('idle')
    }
  }

  useEffect(() => {
    if (installation !== 'started') return
    let active = true
    const timer = window.setInterval(async () => {
      try {
        const { status } = await apiFetch<Installation>('/desktop/updates/installation')
        if (!active) return
        if (status === 'finished') setInstallation('finished')
        if (status === 'failed') {
          setInstallation('idle')
          setInstallError('Установка прервана. Можно запустить её повторно.')
        }
      } catch {
        // The installer may be closing the desktop process.
      }
    }, 2000)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [installation])

  return { version, result, checking, checkError, check, installation, installError, install }
}

export type DesktopUpdateState = ReturnType<typeof useDesktopUpdates>
