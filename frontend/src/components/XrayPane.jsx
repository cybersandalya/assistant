import { useEffect, useState } from 'react'
import { api } from '../api.js'

const MODES = {
  pneumonia: {
    name: 'Пневмония',
    subject: 'пневмонии',
    labels: { normal: 'Норма', pneumonia: 'Пневмония' },
    data: 'PneumoniaMNIST',
    source: 'Набор данных MedMNIST+ (CC BY 4.0)',
    url: 'https://doi.org/10.5281/zenodo.10519652',
    training: 'Сеть обучена на детских снимках PneumoniaMNIST.',
    test: 'Метрики на тестовой выборке',
  },
  tuberculosis: {
    name: 'Туберкулёз',
    subject: 'признаков туберкулёза лёгких',
    labels: { normal: 'Без признаков ТБ', tuberculosis: 'Признаки ТБ' },
    data: 'NLM CXR',
    source: 'Наборы снимков NLM',
    url: 'https://lhncbc.nlm.nih.gov/LHC-publications/pubs/TuberculosisChestXrayDatasets.html',
    training: 'Сеть нормализует контраст и обучается на снимках Shenzhen Hospital CXR и Montgomery County CXR. Тестовая выборка содержит отложенные снимки из обеих коллекций.',
    test: 'Метрики на отложенных снимках',
  },
}
const MAX_BYTES = 15 * 1024 * 1024
const percent = new Intl.NumberFormat('ru-RU', {
  style: 'percent', maximumFractionDigits: 1,
})

function ModelReport({ model, mode, condition }) {
  const { test, splitSizes } = model
  const { tn, fp, fn, tp } = test.confusion
  const metrics = [
    ['Accuracy', test.accuracy], ['Precision', test.precision],
    ['Чувствительность', test.recall], ['Специфичность', test.specificity],
    ['F1', test.f1], ['ROC AUC', test.auc],
  ]

  return (
    <section className="pneumonia-card pneumonia-report" aria-labelledby="pneumonia-method">
      <div>
        <h2 id="pneumonia-method">Как работает модель</h2>
        <p>Снимок переводится в оттенки серого, обрезается по центру до квадрата
          и масштабируется до {model.imageSize} × {model.imageSize}. Свёрточная сеть оценивает
          класс «{mode.labels[condition]}». Этот класс выбирается при оценке от {percent.format(model.threshold)}.</p>
        <p>{mode.training} Контрольная точка с эпохи {model.selectedEpoch}
          {' '}из {model.epochs} выбрана по сбалансированной точности на валидационной выборке.</p>
        <dl className="pneumonia-stats">
          <div><dt>Обучение</dt><dd>{splitSizes.train}</dd></div>
          <div><dt>Валидация</dt><dd>{splitSizes.val}</dd></div>
          <div><dt>Тест</dt><dd>{splitSizes.test}</dd></div>
        </dl>
        <a href={mode.url} target="_blank" rel="noreferrer">
          {mode.source}
        </a>
      </div>
      <div>
        <h2>{mode.test}</h2>
        <dl className="pneumonia-stats">
          {metrics.map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd>{percent.format(value)}</dd></div>
          ))}
        </dl>
        <table className="pneumonia-matrix">
          <caption>Матрица ошибок</caption>
          <thead><tr><th scope="col">Разметка / прогноз</th><th scope="col">{mode.labels.normal}</th><th scope="col">{mode.labels[condition]}</th></tr></thead>
          <tbody>
            <tr><th scope="row">{mode.labels.normal}</th><td>{tn}</td><td>{fp}</td></tr>
            <tr><th scope="row">{mode.labels[condition]}</th><td>{fn}</td><td>{tp}</td></tr>
          </tbody>
        </table>
      </div>
    </section>
  )
}

export default function XrayPane({ active }) {
  const [condition, setCondition] = useState('pneumonia')
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [example, setExample] = useState(null)
  const [result, setResult] = useState(null)
  const [heatmap, setHeatmap] = useState(null)
  const [showHeatmap, setShowHeatmap] = useState(false)
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  const [model, setModel] = useState(null)
  const [modelError, setModelError] = useState('')
  const mode = MODES[condition]
  const visibleMap = showHeatmap ? heatmap : null
  const previewImage = visibleMap?.image || preview

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    setModelError('')
    api.xrayModel(condition, controller.signal)
      .then((metadata) => {
        if (!controller.signal.aborted) setModel(metadata)
      })
      .catch((error) => {
        if (!controller.signal.aborted) setModelError(error.message)
      })
    return () => controller.abort()
  }, [active, condition])

  useEffect(() => {
    if (!file) {
      setPreview(null)
      return
    }
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  function clearAnalysis() {
    setResult(null)
    setHeatmap(null)
    setShowHeatmap(false)
  }

  function changeCondition(next) {
    if (pending || next === condition) return
    setCondition(next)
    setModel(null)
    setModelError('')
    clearAnalysis()
    setError('')
    if (example) {
      setFile(null)
      setExample(null)
    }
  }

  function chooseFile(event) {
    const selected = event.target.files?.[0]
    event.target.value = ''
    if (!selected) return
    clearAnalysis()
    setError('')
    setExample(null)
    if (selected.size > MAX_BYTES || selected.size === 0) {
      setFile(null)
      setError(selected.size ? 'Файл превышает 15 МБ.' : 'Файл пуст.')
      return
    }
    setFile(selected)
  }

  async function loadExample(label) {
    setPending('Загружаю пример…')
    setError('')
    try {
      const blob = await api.xrayExample(condition, label)
      setFile(new File([blob], `${condition}-${label}.png`, { type: blob.type }))
      setExample(label)
      clearAnalysis()
    } catch (error) {
      setError(error.message)
    } finally {
      setPending('')
    }
  }

  async function analyze(event) {
    event.preventDefault()
    if (!file || pending) return
    setPending('Анализирую снимок…')
    clearAnalysis()
    setError('')
    try {
      setResult(await api.analyzeXray(condition, file))
    } catch (error) {
      setError(error.message)
    } finally {
      setPending('')
    }
  }

  async function toggleHeatmap() {
    if (!file || !result || pending) return
    if (heatmap) {
      setShowHeatmap(!showHeatmap)
      return
    }
    setPending('Строю тепловую карту…')
    setError('')
    try {
      const map = await api.analyzeXray(condition, file, 'heatmap')
      setHeatmap(map)
      setShowHeatmap(true)
    } catch (error) {
      setError(error.message)
    } finally {
      setPending('')
    }
  }

  return (
    <div className="pneumonia-scroll">
      <div className="pneumonia-page">
        <header className="pneumonia-intro">
          <h1>Распознавание {mode.subject} на рентгеновских снимках с помощью машинного обучения</h1>
          <p>Учебная демонстрация. Результат модели нельзя использовать для постановки диагноза.</p>
          <div className="answer-mode pneumonia-mode" role="group" aria-label="Режим анализа снимка">
            {Object.entries(MODES).map(([id, option]) => (
              <button key={id} type="button" aria-pressed={condition === id}
                disabled={Boolean(pending)} onClick={() => changeCondition(id)}>{option.name}</button>
            ))}
          </div>
        </header>

        <div className="pneumonia-workspace">
          <form className="pneumonia-card" onSubmit={analyze} aria-labelledby="pneumonia-upload">
            <h2 id="pneumonia-upload">Рентгеновский снимок</h2>
            <div className="pneumonia-preview" id="xray-preview">
              {previewImage
                ? <img src={previewImage} alt={visibleMap
                    ? `Тепловая карта для класса «${mode.labels[visibleMap.label]}»`
                    : 'Загруженный снимок'}
                    onError={() => setError('Не удалось показать снимок. Проверьте, что файл открывается как JPEG или PNG.')} />
                : <span>JPEG или PNG, до 15 МБ</span>}
            </div>
            {visibleMap && (
              <p className="pneumonia-filename small">
                {visibleMap.hasHighlights
                  ? `Класс «${mode.labels[visibleMap.label]}». Ярче выделены области, перекрытие которых сильнее снижало оценку этого класса.`
                  : 'Перекрытие областей не выявило заметного вклада в оценку выбранного класса.'}
                {' '}Показан кадр после обрезки, которую применяет модель.
              </p>
            )}
            {file && <p className="pneumonia-filename">{example ? `${mode.data} · разметка «${mode.labels[example]}»` : file.name}</p>}
            <div className="pneumonia-actions">
              <label className="pneumonia-button pneumonia-file">
                Выбрать файл
                <input type="file" accept="image/jpeg,image/png,.jpg,.jpeg,.png"
                  aria-label="Выбрать снимок" onChange={chooseFile} disabled={Boolean(pending)} />
              </label>
              <button className="pneumonia-button pneumonia-submit" disabled={!file || Boolean(pending)}>
                Анализировать
              </button>
              {result && (
                <button className="pneumonia-button" type="button" disabled={Boolean(pending)}
                  aria-controls="xray-preview" onClick={toggleHeatmap}>
                  {showHeatmap ? 'Показать исходный снимок' : 'Показать тепловую карту'}
                </button>
              )}
            </div>
            <div className="pneumonia-examples">
              <span>Примеры</span>
              {Object.entries(mode.labels).map(([label, title]) => (
                <button key={label} type="button" className="btn-ghost"
                  disabled={Boolean(pending)} onClick={() => loadExample(label)}>{title}</button>
              ))}
            </div>
            {error && <p className="error-text" role="alert">{error}</p>}
          </form>

          <section className="pneumonia-card" aria-labelledby="pneumonia-result">
            <h2 id="pneumonia-result">Результат модели</h2>
            <div role="status" aria-live="polite">
              {pending && <p className="muted">{pending}</p>}
              {!pending && !result && <p className="muted">Выберите снимок или пример и запустите анализ.</p>}
              {result && (
                <>
                  <p className="pneumonia-prediction">{mode.labels[result.label]}</p>
                  {Object.entries(mode.labels).map(([label, title]) => (
                    <div className="pneumonia-score" key={label}>
                      <div><span>{title}</span><strong>{percent.format(result.scores[label])}</strong></div>
                      <progress value={result.scores[label]} max="1" aria-label={`Оценка класса «${title}»`} />
                    </div>
                  ))}
                  <p className="muted small">Порог класса «{mode.labels[condition]}» — {percent.format(result.threshold)}.
                    {' '}Оценки отражают выход сети и не являются клиническими вероятностями.</p>
                </>
              )}
            </div>
            {visibleMap && <p className="muted small">Карта объясняет прогноз модели. Границы очагов на ней не размечены.</p>}
          </section>
        </div>
        {modelError && <p className="error-text" role="status">{modelError}</p>}
        {model && <ModelReport model={model} mode={mode} condition={condition} />}
      </div>
    </div>
  )
}
