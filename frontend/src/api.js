// Тонкий слой над API шлюза. Все ошибки превращаются в Error
// с понятным русским текстом, чтобы компоненты могли просто показать message.

async function request(path, { method = 'GET', json, form, signal } = {}) {
  const options = { method, signal, headers: {} }
  if (json !== undefined) {
    options.headers['Content-Type'] = 'application/json'
    options.body = JSON.stringify(json)
  } else if (form) {
    options.body = form
  }

  let response
  try {
    response = await fetch(path, options)
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new Error('Шлюз не отвечает. Проверьте, что запущен start.bat.')
  }

  const type = response.headers.get('content-type') || ''
  const body = type.includes('application/json') ? await response.json() : null

  if (!response.ok) {
    throw new Error(describeError(body, response.status))
  }
  return body
}

// FastAPI отдаёт detail строкой либо массивом ошибок валидации
function describeError(body, status) {
  const detail = body?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((d) => d.msg || JSON.stringify(d)).join('; ')
  }
  if (status === 404) return 'Не найдено'
  if (status >= 500) return `Ошибка сервера (${status})`
  return `Ошибка запроса (${status})`
}

export const api = {
  health: (signal) => request('/api/health', { signal }),

  listChats: (kind) => request(`/api/chats?kind=${encodeURIComponent(kind)}`),
  createChat: (kind, title = '') => request('/api/chats', { method: 'POST', json: { kind, title } }),
  getChat: (id) => request(`/api/chats/${id}`),
  deleteChat: (id) => request(`/api/chats/${id}`, { method: 'DELETE' }),

  sendChat: (message, chatId) =>
    request('/api/chat', { method: 'POST', json: { message, chatId } }),
}

// crypto.randomUUID есть только в защищённом контексте (https или localhost).
// При открытии по IP в локальной сети его нет — нужен запасной вариант.
export function uid() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID()
  return 'id-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10)
}
