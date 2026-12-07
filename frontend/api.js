const messages = {
  INVITE_LIMIT_REACHED: "Лимит переходов по приглашению исчерпан.",
  INVITE_NOT_AVAILABLE: "Приглашение недоступно или отозвано.",
  PASS_NOT_AVAILABLE: "Срок входа истёк. Откройте актуальное приглашение.",
  OPEN_KEY_EXPIRED: "Срок входа истёк. Запросите новое приглашение у организатора.",
  EVENT_NOT_OPEN: "Мероприятие ещё закрыто.",
  PARTICIPANT_BLOCKED: "Организатор ограничил доступ участника.",
  VOTE_VERSION_CONFLICT: "Голос уже изменён. Карточка обновлена.",
  ROUND_NOT_OPEN: "Раунд уже закрыт или ещё не начался.",
  INVALID_TRANSITION: "Это действие недоступно в текущем состоянии.",
  INVALID_DATES: "Укажите начало и конец мероприятия. Конец должен быть позже начала.",
  INVALID_CALENDAR: "Укажите обе даты. Дата мероприятия должна быть в день окончания приёма или позже.",
  SUBMISSION_DEADLINE_PASSED: "Приём треков и голосование уже завершены.",
  VOTING_MANAGED_BY_DEADLINE: "Голосование закрывается автоматически по дедлайну.",
  INVALID_EXPIRY: "Укажите будущий срок действия приглашения.",
  INVITE_NOT_EDITABLE: "Приглашение уже отозвано или превышает новый лимит.",
  USE_RECOVERY_LINK: "Для этого гостя нужна новая ссылка от организатора.",
  RECOVERY_NOT_AVAILABLE: "Ссылка восстановления истекла или уже использована.",
  PARTICIPANT_NOT_ACTIVE: "Сначала разблокируйте участника.",
  PARTICIPANT_NOT_BLOCKED: "Для массового аннулирования сначала заблокируйте участника.",
  ROUND_READ_ONLY: "Состав раунда можно менять только в черновике.",
  ROUND_TRACKS_UNAVAILABLE: "В составе есть скрытый трек. Отредактируйте черновик перед открытием.",
  TRACK_ALREADY_IN_ROUND: "Трек уже входит в открытый или закрытый раунд.",
  REASON_REQUIRED: "Укажите причину действия.",
  YOUTUBE_RATE_LIMIT: "YouTube временно ограничил поиск. Попробуйте чуть позже.",
  YOUTUBE_SEARCH_TIMEOUT: "YouTube не успел ответить. Повторите поиск или добавьте трек по ссылке.",
  YOUTUBE_VIDEO_NOT_AVAILABLE: "Это видео недоступно. Проверьте ссылку или выберите другое.",
  YOUTUBE_SEARCH_UNAVAILABLE: "Поиск YouTube временно недоступен. Повторите попытку или добавьте трек по ссылке.",
  YOUTUBE_LOOKUP_UNAVAILABLE: "Не удалось получить данные о видео. Повторите попытку позже.",
  SOUNDCLOUD_RATE_LIMIT: "SoundCloud временно ограничил запросы. Попробуйте чуть позже.",
  SOUNDCLOUD_SEARCH_TIMEOUT: "SoundCloud не успел ответить. Повторите поиск или переключитесь на YouTube.",
  SOUNDCLOUD_SEARCH_UNAVAILABLE: "Поиск SoundCloud временно недоступен. Повторите попытку или переключитесь на YouTube.",
  SOUNDCLOUD_TRACK_NOT_AVAILABLE: "Этот трек SoundCloud недоступен. Выберите другой.",
  SOUNDCLOUD_LOOKUP_UNAVAILABLE: "Не удалось получить данные о треке SoundCloud. Повторите попытку позже.",
  INVALID_SOUNDCLOUD_RESPONSE: "SoundCloud вернул неожиданный ответ. Повторите попытку позже.",
  RESULTS_NOT_AVAILABLE: "Итоги доступны после открытия раунда."
};

export class ApiError extends Error {
  constructor(status, code) {
    super(messages[code] ?? ({
      401: "Проверьте логин и пароль или войдите заново.",
      403: "У вашей роли нет доступа к этому действию.",
      404: "Запись не найдена или больше недоступна.",
      409: "Состояние уже изменилось. Обновите страницу и повторите действие.",
      422: "Проверьте заполненные поля.",
      429: "Слишком много запросов. Повторите немного позже.",
      502: "Сервис сейчас недоступен. Повторите немного позже.",
      503: "Сервис сейчас недоступен. Повторите немного позже."
    })[status] ?? "Сервер не смог выполнить запрос.");
    this.status = status;
    this.code = code;
  }
}

export async function api(path, { method = "GET", data, token, headers = {}, signal } = {}) {
  const requestHeaders = { Accept: "application/json", ...headers };
  if (token) requestHeaders.Authorization = `Bearer ${token}`;
  if (data !== undefined) requestHeaders["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method, headers: requestHeaders, body: JSON.stringify(data), signal,
      cache: "no-store", credentials: "same-origin"
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Нет связи с сервером. Проверьте подключение и повторите.");
  }
  if (response.status === 204) return null;
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, payload?.error?.code);
  if (payload === null) throw new Error("Сервер вернул неожиданный ответ.");
  return payload;
}
