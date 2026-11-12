import { useEffect, useState } from 'react'

function formatSeconds(s) {
  return s.toLocaleString('ru-RU', { maximumFractionDigits: 1 }) + ' с'
}

// Фрагменты одного документа — одной плашкой, в порядке близости
function groupSources(sources) {
  const groups = []
  for (const s of sources) {
    let g = groups.find((x) => x.title === s.title)
    if (!g) groups.push((g = { title: s.title, items: [] }))
    g.items.push(s)
  }
  return groups
}

function docName(title) {
  return title.replace(/\.txt$/i, '')
}

// Таймер ожидания: на процессоре ответ идёт десятки секунд,
// и пользователю важно видеть, что система не зависла.
function Waiting({ startedAt }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const seconds = Math.max(0, Math.floor((now - (startedAt || now)) / 1000))
  return (
    <div className="waiting">
      <span className="dots" aria-hidden="true"><i /><i /><i /></span>
      <span>{seconds < 4 ? 'Ищу в базе знаний…' : `Формулирую ответ · ${seconds} с`}</span>
    </div>
  )
}

export default function Message({ message, onRetry }) {
  const { role, text, pending, error, meta = {} } = message
  const isUser = role === 'user'

  if (isUser) {
    return (
      <div className={`msg msg-user${pending ? ' is-pending' : ''}`}>
        <div className="bubble">{text}</div>
      </div>
    )
  }

  if (pending) {
    return (
      <div className="msg msg-bot">
        <div className="bubble"><Waiting startedAt={message.startedAt} /></div>
      </div>
    )
  }

  if (error) {
    return (
      <div className="msg msg-bot">
        <div className="bubble bubble-error" role="alert">
          <div>{error}</div>
          {onRetry && <button className="btn-ghost small" onClick={onRetry}>Повторить</button>}
        </div>
      </div>
    )
  }

  const groups = groupSources(meta.sources || [])
  const total = meta.refused ? undefined : meta.timings?.total

  return (
    <div className="msg msg-bot">
      <div className={`bubble${meta.refused ? ' bubble-refused' : ''}`}>
        <div className="msg-text">{text}</div>

        {groups.length > 0 && (
          <div className="sources" aria-label="Источники">
            {groups.map((g) => (
              <span
                key={g.title}
                className="source"
                title={g.items.map((s) => `фр. ${s.chunk}: расстояние ${s.distance}`).join('\n')}
              >
                {docName(g.title)} · фр. {g.items.map((s) => s.chunk).join(', ')}
              </span>
            ))}
          </div>
        )}

        {(total !== undefined || meta.refused) && (
          <div className="msg-meta">
            {meta.refused && <span>ответа в базе знаний нет</span>}
            {total !== undefined && <span>{formatSeconds(total)}</span>}
          </div>
        )}
      </div>
    </div>
  )
}
