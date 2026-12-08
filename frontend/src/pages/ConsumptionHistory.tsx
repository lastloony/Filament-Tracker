import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { listFilamentConsumption, type FilamentConsumptionPage } from '../api/filaments'
import { ColorSwatch } from '../components/ColorSwatch'

const dateTimeFormat = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' })
const weightFormat = new Intl.NumberFormat('ru-RU', { style: 'unit', unit: 'gram' })

function HistoryEntries({ filamentId }: { filamentId?: number }) {
  const [cursors, setCursors] = useState<number[]>([])
  const [page, setPage] = useState<FilamentConsumptionPage | null>(null)
  const [error, setError] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const beforeId = cursors.at(-1)

  useEffect(() => {
    let cancelled = false
    listFilamentConsumption(filamentId, beforeId)
      .then((result) => { if (!cancelled) setPage(result) })
      .catch(() => { if (!cancelled) setError(true) })
    return () => { cancelled = true }
  }, [filamentId, beforeId, attempt])

  const nextCursor = page?.next_before_id

  return <>
    {error ? <div>
      <p role="alert">Не удалось загрузить историю расхода.</p>
      <button type="button" className="link-button" onClick={() => {
        setError(false)
        setAttempt((value) => value + 1)
      }}>Повторить</button>
    </div> : page === null ? <p role="status">Загрузка истории…</p> : page.items.length === 0 ?
      <p>Пока нет записей о расходе.</p> :
      <div className="consumption-history-table">
        <table aria-label="Списания филамента">
          <thead>
            <tr>
              <th scope="col">Дата и время</th>
              <th scope="col">Катушка</th>
              <th scope="col">Расход</th>
              <th scope="col">Остаток после списания</th>
            </tr>
          </thead>
          <tbody>
            {page.items.map((entry) => <tr key={entry.id}>
              <td><time dateTime={entry.created_at}>{dateTimeFormat.format(new Date(entry.created_at))}</time></td>
              <td>
                <span className="color-cell">
                  <ColorSwatch hex={entry.color_hex} name={entry.color} />
                  <span>{entry.brand} · {entry.material} · {entry.color ?? 'Без цвета'}</span>
                </span>
                <small className="consumption-spool-id">{entry.filament_id === null ? 'Катушка удалена' : `#${entry.filament_id}`}</small>
              </td>
              <td>{weightFormat.format(entry.weight_used_g)}</td>
              <td>{weightFormat.format(entry.weight_remaining_g)}</td>
            </tr>)}
          </tbody>
        </table>
      </div>}
    {(cursors.length > 0 || nextCursor != null) && <div className="pagination">
      <button type="button" disabled={cursors.length === 0} onClick={() => {
        setPage(null)
        setError(false)
        setCursors((values) => values.slice(0, -1))
      }}>Назад</button>
      <button type="button" disabled={nextCursor == null} onClick={() => {
        if (nextCursor == null) return
        setPage(null)
        setCursors((values) => [...values, nextCursor])
      }}>Вперёд</button>
    </div>}
  </>
}

export function ConsumptionHistory() {
  const [params] = useSearchParams()
  const id = Number(params.get('filament_id'))
  const filamentId = Number.isSafeInteger(id) && id > 0 ? id : undefined

  return <section>
    <div className="list-header">
      <h1>История расхода</h1>
      {filamentId !== undefined && <Link to="/consumption">Все катушки</Link>}
    </div>
    {filamentId !== undefined && <p className="filters">Катушка #{filamentId}</p>}
    <HistoryEntries key={filamentId} filamentId={filamentId} />
  </section>
}
