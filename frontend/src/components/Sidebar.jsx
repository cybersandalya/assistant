import { SECTIONS, sectionById } from '../sections.jsx'

function statusOf(health, error) {
  if (error) return { tone: 'bad', text: 'Нет связи со шлюзом' }
  if (!health) return { tone: 'idle', text: 'Проверяю…' }
  if (health.ok) return { tone: 'good', text: 'Всё работает' }
  return { tone: 'warn', text: 'Есть проблемы' }
}

export default function Sidebar({
  section, onSection, chats, activeChatId, onSelectChat, onNewChat, onDeleteChat,
  chatsOpen, health, healthError,
}) {
  const current = sectionById[section]
  const status = statusOf(health, healthError)

  return (
    <aside className={`sidebar${chatsOpen ? ' chats-open' : ''}`}>
      <div className="brand">
        <span className="brand-mark" aria-hidden="true">A</span>
        <span className="brand-name">Ассистент</span>
        {health?.model && <span className="brand-model" title="Чат-модель">{health.model}</span>}
      </div>

      <nav className="nav" aria-label="Разделы">
        {SECTIONS.map((s) => (
          <button
            key={s.id}
            className="nav-item"
            aria-current={s.id === section ? 'page' : undefined}
            onClick={() => onSection(s.id)}
          >
            <span className="nav-icon">{s.icon}</span>
            <span className="nav-text">
              <span className="nav-label">{s.label}</span>
              <span className="nav-hint">{s.hint}</span>
            </span>
            {!s.ready && <span className="badge-soon">скоро</span>}
          </button>
        ))}
      </nav>

      {current.hasChats && (
        <div className="chats">
          <div className="chats-head">
            <span>Чаты</span>
            <button
              className="btn-ghost"
              onClick={onNewChat}
              disabled={!current.ready}
              aria-label="Новый чат"
            >
              + Новый
            </button>
          </div>

          <ul className="chat-list">
            {chats.length === 0 && (
              <li className="chat-empty">
                {current.ready ? 'Здесь появятся ваши чаты' : 'Раздел в разработке'}
              </li>
            )}
            {chats.map((c) => (
              <li key={c.id} className="chat-row">
                <button
                  className="chat-item"
                  aria-current={c.id === activeChatId ? 'true' : undefined}
                  onClick={() => onSelectChat(c.id)}
                  title={c.title}
                >
                  {c.title}
                </button>
                <button
                  className="chat-delete"
                  aria-label={`Удалить чат «${c.title}»`}
                  onClick={() => onDeleteChat(c)}
                >
                  <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none"
                       stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                    <path d="M6 6l12 12M18 6L6 18" />
                  </svg>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className={`status status-${status.tone}`} role="status">
        <span className="status-dot" aria-hidden="true" />
        <span>{status.text}</span>
        {health?.db && <span className="status-extra">{health.chunks} фрагм.</span>}
      </div>
    </aside>
  )
}
