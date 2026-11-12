export default function ComingSoon({ section }) {
  return (
    <div className="soon">
      <div className="soon-card">
        <div className="soon-icon">{section.icon}</div>
        <span className="badge-soon">в разработке</span>
        <h2>{section.label}: {section.hint.toLowerCase()}</h2>
        <p className="muted">Что будет в этом разделе:</p>
        <ul>
          {section.plan.map((item) => <li key={item}>{item}</li>)}
        </ul>
        <p className="muted small">
          Раздел «Текст» уже работает: ответы строятся по той же базе знаний,
          которую будут использовать и остальные разделы.
        </p>
      </div>
    </div>
  )
}
