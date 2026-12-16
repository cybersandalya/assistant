import { useEffect, useRef, useState } from 'react'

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

function Media({ message }) {
  const audio = useRef(null)
  const [blocked, setBlocked] = useState(false)
  useEffect(() => {
    setBlocked(false)
    if (message.autoPlayAudio && audio.current) audio.current.play().catch(() => setBlocked(true))
  }, [message.audioUrl, message.autoPlayAudio])
  function exclusivePlay(event) {
    document.querySelectorAll('audio, video').forEach(node => {
      if (node !== event.currentTarget) node.pause()
    })
  }
  return <>
    {message.imageUrl && <img className="message-image" src={message.imageUrl} alt="Прикреплённое изображение" />}
    {message.audioUrl && <audio ref={audio} onPlay={exclusivePlay} className="message-audio" src={message.audioUrl} controls preload="none"
      aria-label={message.role === 'user' ? 'Запись вопроса' : 'Озвучка ответа'} />}
    {blocked && <p className="media-note">Нажмите воспроизведение, чтобы послушать ответ.</p>}
    {message.videoUrl && <video onPlay={exclusivePlay} className="message-video" src={message.videoUrl} controls playsInline preload="metadata" />}
  </>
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

export default function Message({ message, onRetry, onRegenerateAudio, audioBusy }) {
  const { role, text, pending, error, meta = {} } = message
  const isUser = role === 'user'

  if (isUser) {
    return (
      <div className={`msg msg-user${pending ? ' is-pending' : ''}`}>
        <div className="bubble">{text}<Media message={message} /></div>
      </div>
    )
  }

  if (pending) {
    return (
      <div className="msg msg-bot">
        <div className="bubble">{message.phase || <Waiting startedAt={message.startedAt} />}</div>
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
        {meta.mode && <div className="msg-meta">{meta.mode === 'model' ? 'Обычная модель' : 'По базе знаний'}</div>}
        <Media message={message} />
        {onRegenerateAudio && text && <button className="btn-ghost small" onClick={onRegenerateAudio} disabled={audioBusy}>Переозвучить</button>}
        {meta.counts && <div className="sources">{Object.entries(meta.counts).map(([label,count])=><span className="source" key={label}>{count} × {label}</span>)}</div>}
        {meta.note && <p className="media-note" role="status">{meta.note}</p>}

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
