import { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
import { SECTIONS } from './sections.jsx'
import Sidebar from './components/Sidebar.jsx'
import TextChat from './components/TextChat.jsx'
import PhotoChat from './components/PhotoChat.jsx'
import VoiceChat from './components/VoiceChat.jsx'
import AvatarPane from './components/AvatarPane.jsx'
import XrayPane from './components/XrayPane.jsx'
import ComingSoon from './components/ComingSoon.jsx'
import HealthBanner from './components/HealthBanner.jsx'

const HEALTH_INTERVAL = 15000

export default function App() {
  const [mode, setMode] = useState(() => {
    try { return localStorage.getItem('answerMode') === 'model' ? 'model' : 'rag' } catch { return 'rag' }
  })
  function changeMode(value) {
    setMode(value)
    try { localStorage.setItem('answerMode', value) } catch { /* Настройка действует до закрытия вкладки. */ }
  }
  const [section, setSection] = useState('text')
  const [chats, setChats] = useState({ text: [], voice: [], photo: [] })
  const [activeChat, setActiveChat] = useState({ text: null, voice: null, photo: null })
  const [health, setHealth] = useState(null)
  const [healthError, setHealthError] = useState(null)
  const [chatsOpen, setChatsOpen] = useState(false)   // выезжающий список на узком экране

  // Опрос здоровья: интерфейс продолжает работать, если что-то лежит,
  // просто показывает баннер с именами упавших компонент.
  useEffect(() => {
    let stopped = false
    async function poll() {
      try {
        const h = await api.health()
        if (!stopped) { setHealth(h); setHealthError(null) }
      } catch (e) {
        if (!stopped) setHealthError(e.message)
      }
    }
    poll()
    const timer = setInterval(poll, HEALTH_INTERVAL)
    return () => { stopped = true; clearInterval(timer) }
  }, [])

  const refreshChats = useCallback(async (kind) => {
    try {
      const list = await api.listChats(kind)
      setChats((c) => ({ ...c, [kind]: list }))
    } catch {
      // список чатов не критичен: баннер здоровья и так покажет проблему
    }
  }, [])

  useEffect(() => {
    SECTIONS.filter((s) => s.hasChats && s.ready).forEach((s) => refreshChats(s.id))
  }, [refreshChats])

  const selectChat = (kind, id) => {
    setActiveChat((a) => ({ ...a, [kind]: id }))
    setChatsOpen(false)
  }

  const deleteChat = async (kind, chat) => {
    if (!window.confirm(`Удалить чат «${chat.title}»?`)) return
    try {
      await api.deleteChat(chat.id)
      setChats((c) => ({ ...c, [kind]: c[kind].filter((x) => x.id !== chat.id) }))
      setActiveChat((a) => (a[kind] === chat.id ? { ...a, [kind]: null } : a))
    } catch (e) {
      window.alert(e.message)
    }
  }

  const onChatCreated = (kind, chat) => {
    setChats((c) => ({ ...c, [kind]: [chat, ...c[kind]] }))
    setActiveChat((a) => ({ ...a, [kind]: chat.id }))
  }

  // После ответа обновляем заголовок сразу, а порядок списка — запросом
  const onChatTouched = (kind, id, title) => {
    if (title) {
      setChats((c) => ({
        ...c,
        [kind]: c[kind].map((x) => (x.id === id ? { ...x, title } : x)),
      }))
    }
    refreshChats(kind)
  }

  const activeTitle = (kind) =>
    chats[kind]?.find((c) => c.id === activeChat[kind])?.title || 'Новый чат'

  return (
    <div className="app">
      <Sidebar
        section={section}
        onSection={(id) => { setSection(id); setChatsOpen(false) }}
        chats={chats[section] || []}
        activeChatId={activeChat[section]}
        onSelectChat={(id) => selectChat(section, id)}
        onNewChat={() => selectChat(section, null)}
        onDeleteChat={(chat) => deleteChat(section, chat)}
        chatsOpen={chatsOpen}
        health={health}
        healthError={healthError}
      />

      <main className="main">
        <HealthBanner health={health} error={healthError} />

        {/* Панели не размонтируются при переключении: состояние
            (черновик, ожидание ответа) сохраняется. */}
        {SECTIONS.map((s) => (
          <section key={s.id} className="panel" hidden={s.id !== section} aria-label={s.label}>
            {s.id !== 'pneumonia' && <header className="panel-head">
              <div className="panel-title">
                <span className="panel-section">{s.label}</span>
                {s.hasChats && s.ready && <h1>{activeTitle(s.id)}</h1>}
                {!s.ready && <h1>{s.hint}</h1>}
              </div>
              {s.hasChats && (
                <button
                  className="chats-toggle"
                  aria-expanded={chatsOpen}
                  onClick={() => setChatsOpen((v) => !v)}
                >
                  Чаты
                </button>
              )}
              {['text', 'voice'].includes(s.id) && <div className="answer-mode" role="group" aria-label="Режим ответа">
                <button aria-pressed={mode === 'rag'} onClick={() => changeMode('rag')}>По базе знаний</button>
                <button aria-pressed={mode === 'model'} onClick={() => changeMode('model')}>Обычная модель</button>
              </div>}
            </header>}

            {s.id === 'text' ? (
              <TextChat
                mode={mode}
                chatId={activeChat.text}
                onChatCreated={(chat) => onChatCreated('text', chat)}
                onChatTouched={(id, title) => onChatTouched('text', id, title)}
              />
            ) : s.id === 'voice' ? (
              <VoiceChat
                mode={mode}
                chatId={activeChat.voice}
                onChatCreated={(chat) => onChatCreated('voice', chat)}
                onChatTouched={(id, title) => onChatTouched('voice', id, title)}
              />
            ) : s.id === 'photo' ? (
              <PhotoChat chatId={activeChat.photo} onChatCreated={chat => onChatCreated('photo', chat)} onChatTouched={(id,title) => onChatTouched('photo',id,title)} />
            ) : s.id === 'avatar' ? (
              <AvatarPane active={section === 'avatar'} />
            ) : s.id === 'pneumonia' ? (
              <XrayPane active={section === 'pneumonia'} />
            ) : (
              <ComingSoon section={s} />
            )}
          </section>
        ))}
      </main>

    </div>
  )
}
