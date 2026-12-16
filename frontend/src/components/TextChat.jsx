import { useEffect, useRef, useState } from 'react'
import { api, uid } from '../api.js'
import Message from './Message.jsx'

const SUGGESTIONS = [
  'Что такое переобучение модели?',
  'Зачем в нейронной сети нужна функция активации?',
  'Чем точность отличается от полноты?',
]

export default function TextChat({ mode = 'rag', chatId, onChatCreated, onChatTouched }) {
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [draft, setDraft] = useState('')

  const listRef = useRef(null)
  const inputRef = useRef(null)
  const skipLoadRef = useRef(null)     // чат, который мы сами только что создали
  const currentChatRef = useRef(chatId)

  // Загрузка истории при смене чата
  useEffect(() => {
    currentChatRef.current = chatId
    setLoadError(null)

    if (!chatId) {
      setMessages([])
      return
    }
    // Свой только что созданный чат не перечитываем: сообщения уже на экране
    if (skipLoadRef.current === chatId) {
      skipLoadRef.current = null
      return
    }

    let cancelled = false
    setLoading(true)
    api.getChat(chatId)
      .then((chat) => { if (!cancelled) setMessages(chat.messages) })
      .catch((e) => { if (!cancelled) setLoadError(e.message) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [chatId])

  // Автопрокрутка вниз
  useEffect(() => {
    const el = listRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages])

  // Авторост поля ввода
  useEffect(() => {
    const el = inputRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = Math.min(el.scrollHeight, 180) + 'px'
  }, [draft])

  async function send(text) {
    const question = (text ?? draft).trim()
    if (!question || busy) return

    setDraft('')
    const userTemp = { id: uid(), role: 'user', text: question, pending: true }
    const botTemp = { id: uid(), role: 'assistant', text: '', pending: true, startedAt: Date.now() }
    setMessages((m) => [...m, userTemp, botTemp])
    setBusy(true)

    // Если пока ответ шёл, пользователь ушёл в другой чат, — экран не трогаем:
    // сообщения всё равно сохранены на сервере.
    const stillHere = (id) => currentChatRef.current === id
    let id = chatId

    try {
      if (!id) {
        const chat = await api.createChat('text', '')
        id = chat.id
        skipLoadRef.current = id
        currentChatRef.current = id
        onChatCreated(chat)
      }

      const res = await api.sendChat(question, id, undefined, mode)

      if (stillHere(id)) {
        setMessages((m) => m.map((x) => {
          if (x.id === userTemp.id) return res.userMessage ?? { ...x, pending: false }
          if (x.id === botTemp.id) {
            return res.assistantMessage ?? {
              ...x, pending: false, text: res.answer,
              meta: { sources: res.sources, refused: res.refused, timings: res.timings },
            }
          }
          return x
        }))
      }
      onChatTouched(id, res.chatTitle)
    } catch (e) {
      if (!id || stillHere(id)) {
        // Ошибка не стирает уже показанный вопрос
        setMessages((m) => m.map((x) => {
          if (x.id === userTemp.id) return { ...x, pending: false }
          if (x.id === botTemp.id) return { ...x, pending: false, error: e.message, retry: question }
          return x
        }))
      }
    } finally {
      setBusy(false)
      inputRef.current?.focus()
    }
  }

  function onKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      send()
    }
  }

  const empty = !loading && messages.length === 0

  return (
    <div className="chat">
      <div className="messages" ref={listRef} aria-live="polite" aria-busy={busy || loading}>
        {loading && <div className="center muted">Загружаю переписку…</div>}
        {loadError && <div className="center error-text">{loadError}</div>}

        {empty && !loadError && (
          <div className="welcome">
            <h2>{mode === 'rag' ? 'Спросите что-нибудь по базе знаний' : 'Задайте вопрос модели'}</h2>
            <p className="muted">
              {mode === 'rag' ? 'Ответы по документам базы знаний.' : 'Ответы из знаний модели, без поиска по документам.'}
            </p>
            <div className="suggestions">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="suggestion" onClick={() => send(s)} disabled={busy}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <Message key={m.id} message={m} onRetry={m.retry ? () => send(m.retry) : undefined} />
        ))}
      </div>

      <form className="composer" onSubmit={(e) => { e.preventDefault(); send() }}>
        <div className="composer-box">
          <textarea
            ref={inputRef}
            rows={1}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={mode === 'rag' ? 'Вопрос по базе знаний…' : 'Вопрос модели…'}
            aria-label="Вопрос"
            maxLength={2000}
          />
          <button
            type="submit"
            className="send"
            disabled={busy || !draft.trim()}
            aria-label="Отправить вопрос"
          >
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none"
                 stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M5 12h14M13 6l6 6-6 6" />
            </svg>
          </button>
        </div>
        <div className="composer-hint">Enter — отправить, Shift+Enter — новая строка</div>
      </form>
    </div>
  )
}
