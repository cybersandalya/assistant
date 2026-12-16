import { test, expect } from '@playwright/test'

test('avatar accepts text, polls across tabs and restores the persistent result', async ({ page }) => {
  let job = null, done = false
  const answer = { id: 'a', role: 'assistant', text: 'Ответ аватара', meta: {}, videoUrl: '/api/media/avatar/a/video' }
  await page.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname
    const json = body => route.fulfill({ json: body })
    if (path === '/api/health') return json({ ok: true })
    if (path === '/api/chats') return json([])
    if (path === '/api/avatar/session') return json({ chat: { id: 'avatar', messages: done ? [answer] : [] }, job,
      faces: { photo: true, neutral: true, thinking: false } })
    if (path === '/api/avatar/start') {
      expect(request.postDataJSON()).toEqual({ text: 'Что такое нейрон?', voice: 'photo' })
      job = { jobId: 'j', state: 'queued', progress: { done: 0, total: 0 } }
      return json({ jobId: 'j' })
    }
    if (path === '/api/avatar/job/j') {
      done = true
      job = { ...job, state: 'done', videoUrl: answer.videoUrl }
      return json(job)
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/')
  const avatarTab = page.getByRole('button', { name: /Аватар Говорящее лицо/ })
  await avatarTab.click()
  await page.getByRole('textbox', { name: 'Вопрос аватару' }).fill('Что такое нейрон?')
  await page.getByRole('button', { name: 'Отправить', exact: true }).click()
  await expect(page.getByText('В очереди…')).toBeVisible()
  await page.getByRole('button', { name: /Текст Вопросы по базе знаний/ }).click()
  await expect.poll(() => done).toBe(true)
  await avatarTab.click()
  await expect(page.getByText('Ответ аватара', { exact: true })).toBeVisible()
  await page.reload()
  await avatarTab.click()
  await expect(page.getByText('Ответ аватара', { exact: true })).toBeVisible()
  await expect(page.locator('section:not([hidden]) video')).toHaveCount(1)
  await expect(page.locator('section:not([hidden]) audio')).toHaveCount(0)
  await expect(page.locator('section:not([hidden]) video')).toHaveAttribute('src', answer.videoUrl)
})
