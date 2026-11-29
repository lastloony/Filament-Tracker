import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { apiFetch } from '../api/client'
import type { DesktopUpdateState, UpdateResult } from '../useDesktopUpdates'

export function DesktopUpdateNotice({ updates }: { updates: DesktopUpdateState }) {
  const { pathname } = useLocation()
  if (!updates.result?.update_available || pathname === '/settings') return null
  return (
    <aside className="update-notice" aria-live="polite">
      Доступна версия {updates.result.latest_version}.{' '}
      <Link to="/settings">Открыть настройки обновления</Link>
    </aside>
  )
}

export function DesktopUpdates({ updates }: { updates: DesktopUpdateState }) {
  const { version, result, checking, checkError, check, installation, installError, install } = updates
  const [confirmation, setConfirmation] = useState<UpdateResult | null>(null)
  const [opening, setOpening] = useState(false)
  const [openError, setOpenError] = useState<string | null>(null)
  const confirm = confirmation?.latest_version === result?.latest_version && confirmation?.sha256 === result?.sha256
    ? confirmation : null
  const installing = installation !== 'idle'

  async function openRelease() {
    setOpening(true)
    setOpenError(null)
    try {
      await apiFetch('/desktop/updates/open', { method: 'POST' })
    } catch (error) {
      setOpenError(error instanceof Error ? error.message : 'Не удалось открыть страницу релиза')
    } finally {
      setOpening(false)
    }
  }

  return (
    <section id="desktop-updates" className="chart-card">
      <h2>Обновления приложения</h2>
      {version && <p>Установленная версия {version}</p>}
      <button type="button" disabled={checking || installing} onClick={() => void check()}>
        {checking ? 'Проверяем…' : 'Проверить обновления'}
      </button>
      <div role="status">
        {result && !result.update_available && <p>{result.latest_version === version
          ? 'Установлена актуальная версия.' : 'Установленная версия новее опубликованной.'}</p>}
        {result?.update_available && <p>Доступна версия {result.latest_version}.</p>}
        {installation === 'downloading' && <p>Скачиваем и проверяем установщик, затем сохраняем копию базы…</p>}
        {installation === 'started' && <p>Установщик запущен. Закройте Filament Tracker перед нажатием «Установить» в мастере.</p>}
        {installation === 'finished' && <p>Установщик завершил работу. Перезапустите приложение и проверьте версию.</p>}
      </div>
      {result?.update_available && !confirm && !installing && (
        <button type="button" disabled={checking} onClick={() => setConfirmation(result)}>Установить обновление</button>
      )}
      {confirm && !installing && (
        <div>
          <p>Скачать и запустить установщик версии {confirm.latest_version}? Перед запуском будет сохранена копия базы.</p>
          <button type="button" disabled={checking} onClick={() => {
            setConfirmation(null)
            void install(confirm)
          }}>Скачать и запустить</button>{' '}
          <button type="button" onClick={() => setConfirmation(null)}>Отмена</button>
        </div>
      )}
      {(result?.update_available || checkError || installError) && !installing && (
        <button type="button" className="link-button" disabled={opening} onClick={openRelease}>
          {opening ? 'Открываем…' : 'Открыть страницу релиза'}
        </button>
      )}
      {checkError && <p role="alert">{checkError}</p>}
      {installError && <p role="alert">{installError}</p>}
      {openError && <p role="alert">{openError}</p>}
    </section>
  )
}
