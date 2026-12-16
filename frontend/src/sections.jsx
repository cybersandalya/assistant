// Описание разделов приложения: подписи, иконки и то, что в них будет.

const icon = (d) => (
  <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none"
       stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    {d}
  </svg>
)

export const SECTIONS = [
  {
    id: 'text',
    label: 'Текст',
    hint: 'Вопросы по базе знаний',
    hasChats: true,
    ready: true,
    icon: icon(<path d="M4 5h16v11H9l-5 4z" />),
  },
  {
    id: 'voice',
    label: 'Голос',
    hint: 'Спросить голосом',
    hasChats: true,
    ready: true,
    icon: icon(<><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></>),
    plan: [
      'Запись вопроса с микрофона прямо в браузере',
      'Распознавание речи через Whisper',
      'Ответ по базе знаний, как во вкладке «Текст»',
      'Озвучка ответа через F5-TTS с повтором по кнопке',
    ],
  },
  {
    id: 'photo',
    label: 'Фото',
    hint: 'Что на картинке',
    hasChats: true,
    ready: true,
    icon: icon(<><rect x="3" y="5" width="18" height="14" rx="2" /><circle cx="9" cy="11" r="2" /><path d="M21 17l-5-5-8 7" /></>),
    plan: [
      'Загрузка картинки кликом, перетаскиванием или вставкой из буфера',
      'Поиск объектов детектором YOLO',
      'Ответ на вопрос вроде «сколько котят?» по списку найденных объектов',
      'Программная проверка ответа: число и объект должны совпадать с детекцией',
    ],
  },
  {
    id: 'avatar',
    label: 'Аватар',
    hint: 'Говорящее лицо',
    hasChats: false,
    ready: true,
    icon: icon(<><circle cx="12" cy="9" r="4" /><path d="M5 20c1.5-3.5 4-5 7-5s5.5 1.5 7 5" /></>),
    plan: [
      'Вопрос голосом, ответ голосом',
      'Лицо из заранее записанных видеофрагментов',
      'Синхронизация губ с ответом',
      'Работа в фоне с отображением стадий: слушаю → думаю → говорю',
    ],
  },
  {
    id: 'pneumonia',
    label: 'Курсовая',
    hint: 'Анализ рентгеновских снимков',
    hasChats: false,
    ready: true,
    icon: icon(<><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M12 6v12M11 10C8 8 7 12 7 15c0 1 2 2 4 0m2-5c3-2 4 2 4 5 0 1-2 2-4 0" /></>),
  },
]

export const sectionById = Object.fromEntries(SECTIONS.map((s) => [s.id, s]))
