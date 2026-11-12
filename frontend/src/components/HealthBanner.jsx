const NAMES = { whisper: 'Whisper', tts: 'синтез речи', yolo: 'YOLO' }

export function problemsOf(health, error) {
  if (error) return [error]
  if (!health) return []

  const problems = []
  if (!health.ollama) problems.push('Ollama не отвечает')
  else if (health.missingModels?.length) {
    problems.push(`в Ollama нет моделей: ${health.missingModels.join(', ')}`)
  }
  if (!health.db) problems.push('база данных недоступна')
  else if (health.chunks === 0) problems.push('база знаний пуста — запустите индексацию')

  for (const key of Object.keys(NAMES)) {
    if (health[key] === false) problems.push(`${NAMES[key]} не отвечает`)
  }
  return problems
}

export default function HealthBanner({ health, error }) {
  const problems = problemsOf(health, error)
  if (problems.length === 0) return null

  return (
    <div className="banner" role="status">
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none"
           stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" />
      </svg>
      <span>
        <strong>Не всё работает:</strong> {problems.join('; ')}.
      </span>
    </div>
  )
}
