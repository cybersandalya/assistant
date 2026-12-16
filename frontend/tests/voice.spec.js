import { test, expect } from '@playwright/test'

async function setup(page, { ttsFails = false, ragFails = false } = {}) {
  let messages = []
  const chat = { id: 'voice-chat', kind: 'voice', title: 'Вопрос голосом' }
  await page.addInitScript(() => {
    window.__stoppedTracks = 0
    Object.defineProperty(navigator, 'mediaDevices', { value: {
      getUserMedia: async () => ({ getTracks: () => [{ stop: () => window.__stoppedTracks++ }] }),
    }, configurable: true })
    window.MediaRecorder = class {
      static isTypeSupported() { return true }
      constructor() { this.state = 'inactive'; this.mimeType = 'audio/webm;codecs=opus' }
      start() { this.state = 'recording' }
      stop() {
        this.state = 'inactive'
        this.ondataavailable?.({ data: new Blob([new Uint8Array(2048)], { type: this.mimeType }) })
        setTimeout(() => this.onstop?.(), 0)
      }
    }
    window.__hiddenAudioPlayers = 0
    window.Audio = class { constructor() { window.__hiddenAudioPlayers++ } async play() {} pause() {} }
  })
  await page.route('**/api/**', async (route) => {
    const request = route.request(), path = new URL(request.url()).pathname
    const json = (body, status = 200) => route.fulfill({ status, json: body })
    if (path === '/api/health') return json({ ok: true, ollama: true, db: true, chunks: 20 })
    if (path === '/api/chats') return json(request.method() === 'POST' ? chat : request.url().includes('kind=voice') ? [chat] : [])
    if (path === '/api/chats/voice-chat') return json({ ...chat, messages })
    if (path === '/api/transcribe') return json({ text: 'Что такое нейрон?' })
    if (path === '/api/chats/voice-chat/messages') {
      messages = [{ id: 'user-1', role: 'user', text: 'Что такое нейрон?', meta: {},
        audioUrl: '/api/media/voice-chat/0/audio' }]
      return json(messages[0])
    }
    if (path === '/api/chat') {
      expect(request.postDataJSON().userMessageId).toBe('user-1')
      expect(messages[0].audioUrl).toBeTruthy()
      if (ragFails) return json({ detail: 'Модель недоступна' }, 503)
      messages = [
        messages[0],
        { id: 'bot-1', role: 'assistant', text: 'Нейрон — вычислительный элемент.', meta: { sources: [] } },
      ]
      return json({ answer: messages[1].text, userMessage: messages[0], assistantMessage: messages[1], chatTitle: chat.title })
    }
    if (path.endsWith('/note')) {
      const note = request.postDataJSON().note
      messages[1] = { ...messages[1], meta: { ...messages[1].meta, note } }
      return json(messages[1])
    }
    if (path.endsWith('/audio')) {
      const index = path.includes('user-1') ? 0 : 1
      messages[index] = { ...messages[index], audioUrl: `/api/media/voice-chat/${index}/audio` }
      return json(messages[index])
    }
    if (path === '/api/tts') return ttsFails
      ? json({ detail: 'Сервис TTS недоступен' }, 503)
      : route.fulfill({ contentType: 'audio/wav', body: Buffer.from('RIFF0000WAVE') })
    if (path.startsWith('/api/media/')) return route.fulfill({ contentType: 'audio/wav', body: Buffer.from('RIFF0000WAVE') })
    return json({ detail: `Unexpected ${path}` }, 404)
  })
  await page.goto('/')
  await page.getByRole('button', { name: /Голос Спросить голосом/ }).click()
}

async function record(page) {
  await page.getByRole('button', { name: 'Записать вопрос', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Остановить запись' })).toBeEnabled()
  await page.getByRole('button', { name: 'Остановить запись' }).click()
}

test('records, transcribes, answers, saves both audios and restores history', async ({ page }) => {
  await setup(page)
  await record(page)
  await expect(page.getByText('Нейрон — вычислительный элемент.', { exact: true })).toBeVisible()
  await expect(page.locator('section:not([hidden]) audio')).toHaveCount(2)
  await expect(page.getByRole('button', { name: 'Записать вопрос', exact: true })).toBeEnabled()
  expect(await page.evaluate(() => window.__stoppedTracks)).toBe(1)
  expect(await page.evaluate(() => window.__hiddenAudioPlayers)).toBe(0)
  await page.getByRole('button', { name: 'Новый чат', exact: true }).click()
  await page.getByRole('button', { name: 'Вопрос голосом', exact: true }).click()
  await expect(page.locator('section:not([hidden]) audio')).toHaveCount(2)
  await expect(page.getByText('Что такое нейрон?', { exact: true })).toBeVisible()
})

test('can regenerate a saved voice answer without another model question', async ({ page }) => {
  await setup(page)
  await record(page)
  const regenerate = page.getByRole('button', { name: 'Переозвучить', exact: true })
  await expect(regenerate).toBeEnabled()
  const request = page.waitForRequest(r => r.url().endsWith('/api/tts'))
  await regenerate.click()
  expect((await request).postDataJSON().text).toBe('Нейрон — вычислительный элемент.')
  await expect(regenerate).toBeEnabled()
  await expect(page.locator('section:not([hidden]) audio').last()).toHaveAttribute('src', /\?v=/)
})

test('TTS failure keeps the answer and persists a note', async ({ page }) => {
  await setup(page, { ttsFails: true })
  await record(page)
  await expect(page.getByText('Нейрон — вычислительный элемент.', { exact: true })).toBeVisible()
  await expect(page.getByText('Не удалось озвучить: Сервис TTS недоступен', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Новый чат', exact: true }).click()
  await page.getByRole('button', { name: 'Вопрос голосом', exact: true }).click()
  await expect(page.getByText('Не удалось озвучить: Сервис TTS недоступен', { exact: true })).toBeVisible()
})

test('recording survives section switch and cancellation releases the microphone', async ({ page }) => {
  await setup(page)
  await page.getByRole('button', { name: 'Записать вопрос', exact: true }).click()
  await page.getByRole('button', { name: /Текст Вопросы по базе знаний/ }).click()
  await page.getByRole('button', { name: /Голос Спросить голосом/ }).click()
  await expect(page.getByRole('button', { name: 'Остановить запись' })).toBeVisible()
  await page.getByRole('button', { name: 'Отменить запись' }).click()
  await expect(page.getByRole('button', { name: 'Записать вопрос', exact: true })).toBeEnabled()
  expect(await page.evaluate(() => window.__stoppedTracks)).toBe(1)
  await expect(page.getByText('Что такое нейрон?', { exact: true })).toHaveCount(0)
})

test('model failure keeps the recording and transcript in history', async ({ page }) => {
  await setup(page, { ragFails: true })
  await record(page)
  await expect(page.getByRole('alert')).toHaveText('Модель недоступна')
  await page.getByRole('button', { name: 'Новый чат', exact: true }).click()
  await page.getByRole('button', { name: 'Вопрос голосом', exact: true }).click()
  await expect(page.getByText('Что такое нейрон?', { exact: true })).toBeVisible()
  await expect(page.locator('section:not([hidden]) audio')).toHaveCount(1)
})

test('recording stops automatically after thirty seconds', async ({ page }) => {
  await setup(page)
  await page.clock.install()
  await page.getByRole('button', { name: 'Записать вопрос', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Остановить запись' })).toBeVisible()
  await page.clock.fastForward(30001)
  await expect(page.getByRole('button', { name: 'Остановить запись' })).toHaveCount(0)
  await expect(page.getByText('Нейрон — вычислительный элемент.', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => window.__stoppedTracks)).toBe(1)
})
