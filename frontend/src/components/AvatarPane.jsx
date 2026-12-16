import { useEffect, useRef, useState } from 'react'
import { api, uid } from '../api.js'
import Message from './Message.jsx'

const phases = { queued: 'В очереди', listening: 'Распознаю речь', thinking: 'Думаю',
  speaking: 'Озвучиваю ответ', syncing: 'Синхронизирую губы', done: 'Готово', error: 'Ошибка' }
const running = job => job && !['done', 'error'].includes(job.state)

export default function AvatarPane({ active }) {
  const [face, setFace] = useState('photo')
  const [faces, setFaces] = useState({})
  const [messages, setMessages] = useState([])
  const [job, setJob] = useState(null)
  const [error, setError] = useState('')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const mounted = useRef(true), list = useRef(null), lock = useRef(false)

  async function refresh() {
    const result = await api.avatarSession()
    if (!mounted.current) return
    setMessages(result.chat.messages)
    setFaces(result.faces)
    setJob(result.job)
    setLoaded(true)
    setFace(current => result.faces[current] ? current : Object.keys(result.faces).find(k => result.faces[k]) || 'photo')
  }
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    if (active && !loaded) refresh().catch(e => setError(e.message))
  }, [active, loaded])
  useEffect(() => {
    if (!running(job)) return
    let stopped = false, timeout
    async function poll() {
      try {
        const next = await api.avatarJob(job.jobId)
        if (stopped) return
        setJob(next); setError('')
        if (!running(next)) {
          await refresh()
          return
        }
      } catch (e) { if (!stopped) setError(e.message) }
      if (!stopped) timeout = setTimeout(poll, 4000)
    }
    timeout = setTimeout(poll, 4000)
    return () => { stopped = true; clearTimeout(timeout) }
  }, [job?.jobId, job?.state])
  useEffect(() => { if (list.current) list.current.scrollTop = list.current.scrollHeight }, [messages, job?.transcript, job?.answer])

  async function submit(event) {
    event.preventDefault()
    const question = text.trim()
    if (!question || lock.current || running(job)) return
    setBusy(true); lock.current = true; setError('')
    const pending = uid()
    setMessages(items => [...items, { id: pending, role: 'user', text: question, pending: true }])
    try {
      const { jobId } = await api.startAvatar(question, face)
      if (mounted.current) {
        setText('')
        setJob({ jobId, state: 'queued', transcript: question, progress: { done: 0, total: 0 } })
      }
    } catch (e) {
      if (mounted.current) {
        setError(e.message)
        setMessages(items => items.filter(m => m.id !== pending))
      }
    } finally { lock.current = false; if (mounted.current) setBusy(false) }
  }

  const working = running(job)
  return <div className="chat avatar-chat">
    <div className="messages" ref={list}>
      {messages.length === 0 && !working && <div className="avatar-preview">
        {faces[face] ? face === 'photo'
          ? <img src="/api/avatar/clip/photo" alt="Лицо аватара" />
          : <video key={face} src={`/api/avatar/clip/${face}`} muted playsInline controls />
          : <p className="muted">Добавьте avatar.png (или avatar.jpg) либо neutral.mp4 в папку avatar и нажмите «Обновить лицо».</p>}
      </div>}
      {messages.map(message => <Message key={message.id} message={{ ...message, audioUrl: null }} />)}
      {working && <div className="avatar-progress" role="status">
        <strong>{phases[job.state]}…</strong>
        {job.transcript && <p>Вопрос: {job.transcript}</p>}
        {job.answer && <p>{job.answer}</p>}
        {job.state === 'syncing' && job.progress?.total > 0 && <p>{job.progress.done}/{job.progress.total} окон</p>}
      </div>}
    </div>
    <form className="composer voice-composer" onSubmit={submit}>
      {(error || job?.error) && <p className="error-text" role="alert">{error || job.error}</p>}
      <div className="voice-controls">
        <label>Лицо <select aria-label="Лицо аватара" value={face} disabled={working || busy}
          onChange={e => setFace(e.target.value)}>
          <option value="photo" disabled={!faces.photo}>Фото</option>
          <option value="neutral" disabled={!faces.neutral}>Нейтральное</option>
          <option value="thinking" disabled={!faces.thinking}>Задумчивое</option>
        </select></label>
        <button type="button" className="btn-ghost" disabled={working || busy} onClick={() => refresh().then(() => setError('')).catch(e => setError(e.message))}>Обновить лицо</button>
      </div>
      <div className="avatar-input">
        <textarea aria-label="Вопрос аватару" placeholder="Напишите вопрос аватару…" value={text}
          onChange={e => setText(e.target.value)} maxLength={2000} rows={2} disabled={busy || working}
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.currentTarget.form.requestSubmit() } }} />
        <button type="submit" disabled={working || busy || !faces[face] || !text.trim()}>Отправить</button>
      </div>
      <p className="muted">Ответ по базе знаний — одним видео со звуком. Обработка на CPU может занять несколько минут.</p>
    </form>
  </div>
}
