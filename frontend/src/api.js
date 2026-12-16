// Тонкий слой над API шлюза. Все ошибки превращаются в Error
// с понятным русским текстом, чтобы компоненты могли просто показать message.

async function request(path, { method = 'GET', json, form, signal, blob = false } = {}) {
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
  return blob ? response.blob() : body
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
  avatarSession: () => request('/api/avatar/session'),
  avatarJob: (id) => request(`/api/avatar/job/${id}`),
  startAvatar: (text, voice) => request('/api/avatar/start', { method: 'POST', json: { text, voice } }),
  vision: (file, question, chatId) => { const form = new FormData(); form.append('file',file); form.append('question',question); form.append('chatId',chatId); return request('/api/vision',{method:'POST',form}) },
  health: (signal) => request('/api/health', { signal }),
  xrayModel: (condition, signal) => request(`/api/${condition}/model`, { signal }),
  xrayExample: (condition, label) => request(`/api/${condition}/examples/${label}`, { blob: true }),
  analyzeXray: (condition, file, action = 'predict') => {
    const form = new FormData()
    form.append('file', file)
    return request(`/api/${condition}/${action}`, { method: 'POST', form })
  },

  listChats: (kind) => request(`/api/chats?kind=${encodeURIComponent(kind)}`),
  createChat: (kind, title = '') => request('/api/chats', { method: 'POST', json: { kind, title } }),
  getChat: (id) => request(`/api/chats/${id}`),
  deleteChat: (id) => request(`/api/chats/${id}`, { method: 'DELETE' }),

  sendChat: (message, chatId, userMessageId, mode = 'rag') =>
    request('/api/chat', { method: 'POST', json: { message, chatId, userMessageId, mode } }),

  saveVoiceQuestion: (chatId, text, audio) => {
    const form = new FormData()
    form.append('role', 'user')
    form.append('text', text)
    form.append('audio', audio, audioFilename(audio))
    return request(`/api/chats/${chatId}/messages`, { method: 'POST', form })
  },

  transcribe: (audio) => {
    const form = new FormData()
    form.append('file', audio, audioFilename(audio))
    return request('/api/transcribe', { method: 'POST', form })
  },
  tts: (text) => request('/api/tts', { method: 'POST', json: { text }, blob: true }),
  setMessageNote: (chatId, messageId, note) => request(
    `/api/chats/${chatId}/messages/${messageId}/note`, { method: 'PATCH', json: { note } }),
  attachAudio: (chatId, messageId, audio) => {
    const form = new FormData()
    form.append('audio', audio, audioFilename(audio))
    return request(`/api/chats/${chatId}/messages/${messageId}/audio`, { method: 'POST', form })
  },
}

function audioFilename(audio) {
  const type = audio.type.split(';')[0]
  const suffix = { 'audio/wav': 'wav', 'audio/ogg': 'ogg', 'audio/mp4': 'mp4',
    'audio/mpeg': 'mp3' }[type] || 'webm'
  return `recording.${suffix}`
}

// crypto.randomUUID есть только в защищённом контексте (https или localhost).
// При открытии по IP в локальной сети его нет — нужен запасной вариант.
export function uid() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID()
  return 'id-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10)
}
