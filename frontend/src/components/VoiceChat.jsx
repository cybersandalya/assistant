import { useEffect, useRef, useState } from 'react'
import { api, uid } from '../api.js'
import Message from './Message.jsx'

const MAX_RECORD_MS = 30000

export default function VoiceChat({ mode = 'rag', chatId, onChatCreated, onChatTouched }) {
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [phase, setPhase] = useState('')
  const [recording, setRecording] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const list = useRef(null)
  const recorder = useRef(null)
  const stream = useRef(null)
  const stopTimer = useRef(null)
  const secondsTimer = useRef(null)
  const busy = useRef(false)
  const mounted = useRef(true)
  const currentChat = useRef(chatId)
  const skipLoad = useRef(null)
  const urls = useRef(new Set())

  function releaseMic() {
    clearTimeout(stopTimer.current)
    clearInterval(secondsTimer.current)
    stream.current?.getTracks().forEach((track) => track.stop())
    stream.current = null
  }

  function cancelRecording() {
    if (recorder.current) {
      recorder.current.onstop = null
      if (recorder.current.state !== 'inactive') recorder.current.stop()
      recorder.current = null
    }
    releaseMic()
    if (mounted.current) { setRecording(false); setSeconds(0) }
  }

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      cancelRecording()
      list.current?.querySelectorAll('audio').forEach(audio => audio.pause())
      urls.current.forEach((url) => URL.revokeObjectURL(url))
      urls.current.clear()
    }
  }, [])

  useEffect(() => {
    currentChat.current = chatId
    setError(null)
    setLoading(false)
    if (skipLoad.current === chatId && chatId) {
      skipLoad.current = null
      return
    }
    cancelRecording()
    list.current?.querySelectorAll('audio').forEach(audio => audio.pause())
    urls.current.forEach((url) => URL.revokeObjectURL(url))
    urls.current.clear()
    setMessages([])
    if (!chatId) return
    let cancelled = false
    setLoading(true)
    api.getChat(chatId)
      .then((chat) => { if (!cancelled) setMessages(chat.messages) })
      .catch((e) => { if (!cancelled) setError(e.message) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [chatId])

  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight
  }, [messages, phase])

  function localUrl(blob) {
    const url = URL.createObjectURL(blob)
    urls.current.add(url)
    return url
  }

  async function processRecording(audio) {
    if (audio.size < 1024) {
      setError('Запись слишком короткая. Скажите вопрос ещё раз.')
      return
    }
    busy.current = true
    let id = chatId
    const recordingUrl = localUrl(audio)
    const userId = uid(), botId = uid()
    const here = () => mounted.current && currentChat.current === id
    const patch = (mid, fields) => {
      if (here()) setMessages((items) => items.map((m) => m.id === mid ? { ...m, ...fields } : m))
    }
    setMessages((items) => [...items,
      { id: userId, role: 'user', text: 'Голосовое сообщение', audioUrl: recordingUrl, pending: true },
    ])
    setError(null)
    setPhase('Распознаю…')
    let answerSaved = false
    let questionSaved = false
    async function saveNote(message, note) {
      patch(message.id, { meta: { ...message.meta, note } })
      try { await api.setMessageNote(id, message.id, note) } catch { /* Заметка остаётся на экране. */ }
    }
    try {
      const { text } = await api.transcribe(audio)
      if (!here()) return
      patch(userId, { text })
      if (!id) {
        const chat = await api.createChat('voice')
        // Не переключаем пользователя обратно, если он уже ушёл в другой чат.
        if (!here()) return
        id = chat.id
        skipLoad.current = id
        currentChat.current = id
        onChatCreated(chat)
      }
      setPhase('Думаю…')
      const user = await api.saveVoiceQuestion(id, text, audio)
      questionSaved = true
      patch(userId, { ...user, pending: false })
      URL.revokeObjectURL(recordingUrl)
      urls.current.delete(recordingUrl)
      onChatTouched(id, text)
      if (!here()) return
      setMessages((items) => [...items, { id: botId, role: 'assistant', text: '', pending: true,
        phase: 'Думаю…', startedAt: Date.now() }])
      const result = await api.sendChat(text, id, user.id, mode)
      let assistant = result.assistantMessage
      answerSaved = true
      patch(botId, { ...assistant, pending: false })
      onChatTouched(id, result.chatTitle)
      // Текст ответа уже сохранён; ошибка озвучки не удаляет переписку.
      if (mounted.current) setPhase('Озвучиваю…')
      try {
        const wav = await api.tts(result.answer)
        const url = here() ? localUrl(wav) : null
        try {
          assistant = await api.attachAudio(id, assistant.id, wav)
        } catch (e) {
          assistant = { ...assistant, audioUrl: url,
            meta: { ...assistant.meta, note: `Озвучка не сохранена: ${e.message}` } }
          await saveNote(assistant, assistant.meta.note)
        }
        patch(assistant.id, assistant)
        if (here()) patch(assistant.id, { autoPlayAudio: true })

      } catch (e) {
        await saveNote(assistant, `Не удалось озвучить: ${e.message}`)
      }
    } catch (e) {
      if (here()) {
        setError(e.message)
        setMessages((items) => items.filter((m) => m.id !== botId)
          .map((m) => m.id === userId ? { ...m, pending: false } : m))
      }
    } finally {
      busy.current = false
      if (mounted.current) setPhase('')
      if (id && (questionSaved || answerSaved)) onChatTouched(id)
    }
  }

  async function regenerate(message) {
    if (busy.current || recording || !chatId) return
    busy.current = true
    const origin = chatId
    setPhase('Переозвучиваю…'); setError(null)
    try {
      const wav = await api.tts(message.text)
      const saved = await api.attachAudio(origin, message.id, wav)
      await api.setMessageNote(origin, message.id, '')
      if (currentChat.current === origin && mounted.current) {
        setMessages(items => items.map(item => item.id === message.id
          ? { ...saved, audioUrl: saved.audioUrl + '?v=' + Date.now(),
              meta: { ...saved.meta, note: '' }, autoPlayAudio: true } : item))
      }
    } catch (e) { if (mounted.current && currentChat.current === origin) setError(e.message) }
    finally { busy.current = false; if (mounted.current) setPhase('') }
  }

  async function startRecording() {
    if (busy.current || recording) return
    if (!navigator.mediaDevices?.getUserMedia || !globalThis.MediaRecorder) {
      setError('Запись недоступна. Откройте приложение через localhost или HTTPS в браузере с поддержкой микрофона.')
      return
    }
    setError(null)
    busy.current = true
    setPhase('Подключаю микрофон…')
    const originChat = currentChat.current
    try {
      const media = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (!mounted.current || originChat !== currentChat.current) {
        media.getTracks().forEach((track) => track.stop())
        return
      }
      stream.current = media
      const options = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? { mimeType: 'audio/webm;codecs=opus' } : undefined
      const rec = new MediaRecorder(media, options)
      recorder.current = rec
      const chunks = []
      rec.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data) }
      rec.onstop = () => {
        releaseMic()
        recorder.current = null
        setRecording(false)
        processRecording(new Blob(chunks, { type: rec.mimeType || chunks[0]?.type || 'audio/webm' }))
      }
      rec.onerror = () => {
        cancelRecording()
        setError('Не удалось записать звук. Проверьте микрофон.')
      }
      rec.start()
      setRecording(true)
      setSeconds(0)
      const started = Date.now()
      secondsTimer.current = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 250)
      stopTimer.current = setTimeout(() => { if (rec.state === 'recording') rec.stop() }, MAX_RECORD_MS)
    } catch (e) {
      releaseMic()
      if (mounted.current) setError(e.name === 'NotAllowedError'
        ? 'Разрешите браузеру доступ к микрофону и попробуйте снова.'
        : 'Не удалось включить микрофон. Проверьте подключение и настройки браузера.')
    } finally {
      busy.current = false
      if (mounted.current) setPhase('')
    }
  }

  return (
    <div className="chat">
      <div className="messages" ref={list} aria-live="polite" aria-busy={loading || !!phase}>
        {loading && <div className="center muted">Загружаю переписку…</div>}
        {!loading && messages.length === 0 && (
          <div className="welcome">
            <h2>Задайте вопрос голосом</h2>
            <p className="muted">Нажмите на микрофон и произнесите вопрос. Максимальная длина записи — 30 секунд.</p>
          </div>
        )}
        {messages.map((message) => <Message key={message.id} message={message} onRegenerateAudio={() => regenerate(message)} audioBusy={!!phase || recording} />)}
      </div>
      <div className="composer voice-composer">
        {error && <p className="error-text" role="alert">{error}</p>}
        <div className="voice-controls">
          <button className={`record-button${recording ? ' is-recording' : ''}`}
            aria-label={recording ? 'Остановить запись' : 'Записать вопрос'}
            aria-pressed={recording} disabled={!!phase || loading}
            onClick={() => recording ? recorder.current?.stop() : startRecording()}>
            {recording ? '■ Остановить' : '● Записать вопрос'}
          </button>
          <span role="status">{recording ? `Запись · ${seconds} / 30 с` : phase || 'Готов к записи'}</span>
        </div>
        {recording && <button className="btn-ghost" onClick={cancelRecording}>Отменить запись</button>}
      </div>
    </div>
  )
}
