# API голосования за треки

Префикс: `/api/v1`. Swagger: `/docs`. Экспорт из приложения: [openapi.json](openapi.json).
JSON, идентификаторы UUID, даты ISO 8601 с часовым поясом. Клиент получает JWT через вход
или регистрацию и передаёт `Authorization: Bearer <access_token>`. Участник ограничен своим
мероприятием, администратор — мероприятиями, которыми владеет.

| Метод и путь после префикса | Роль и назначение |
|---|---|
| POST /auth/admin | Гость: login, password → JWT |
| POST /invites/open | Гость: X-Invite-Token и Idempotency-Key → пропуск на 30 минут |
| POST /auth/join | Гость: pass_token и name → JWT, participant_id, event_id |
| POST /auth/logout | Сессия: отзыв текущего JWT, 204 |
| GET, POST /events | Администратор: список без архива, создание черновика |
| GET, PUT /events/{eid} | Участник или владелец: чтение; владелец: замена редактируемых полей |
| POST /events/{eid}/state/{target} | Владелец: open, closed, archived |
| GET, POST /events/{eid}/invites | Владелец: список, создание (limit, expires_at) |
| PUT, DELETE /events/{eid}/invites/{iid} | Владелец: лимит и срок либо отзыв (204) |
| GET /events/{eid}/participants | Владелец: список участников |
| PUT /events/{eid}/participants/{pid} | Владелец: name, status (active или blocked) |
| GET /events/{eid}/youtube/search?q=… | Сессия: до 10 результатов поиска YouTube по названию или исполнителю |
| GET, POST /events/{eid}/tracks | Сессия: список, добавление по external_id (ID YouTube из 11 символов) |
| PUT /events/{eid}/tracks/{tid} | Владелец: display_title и status (active или hidden) |
| GET, POST /events/{eid}/rounds | Сессия: список; владелец: черновик с title и track_ids |
| POST /events/{eid}/rounds/{rid}/state/{target} | Владелец: открыть или закрыть раунд |
| GET /events/{eid}/rounds/{rid}/cards | Сессия: карточки, ссылка YouTube и embed_url, свой голос и версия |
| POST /events/{eid}/rounds/{rid}/cards/{cid}/exclude | Владелец: исключить карточку с reason |
| PUT /events/{eid}/rounds/{rid}/cards/{cid}/vote | Участник: value и version для своего голоса |
| PUT /events/{eid}/rounds/{rid}/cards/{cid}/votes/{pid} | Владелец: исправить существующий голос с reason |
| GET /events/{eid}/rounds/{rid}/results | Владелец: открытый или закрытый раунд; гость с JWT: закрытый |

27 операций на 21 пути. PUT использует полный набор редактируемых полей. Архивирование,
отзыв, скрытие и отмена сохраняют историю. Создание ресурсов обычно возвращает 201,
чтение и изменение — 200. Повторное предложение возвращает тот же UUID.

Клиент создаёт криптографически случайный ключ открытия длиной 32–150 символов
и хранит его в браузерной сессии. Повтор с тем же ключом не расходует переход.
Полученный токен приглашения передаётся через заголовок API, а не в URL запроса.
Повтор регистрации с действующим пропуском выдаёт JWT тому же участнику.

Первый голос: `{"value":"like","version":0}`. Правка передаёт последнюю известную версию.
Допустимы like, dislike, void. Повтор того же значения возвращает текущий голос;
другая оценка с устаревшей версией даёт 409. В очереди клиент использует карточки
с vote=null или vote=void. Для будущего плеера возвращается embed_url, а permalink_url ведёт на страницу YouTube.
Исторические карточки SoundCloud отдаются с прежней ссылкой и embed_url=null.

Формат ошибок приложения: `{"error":{"code":"VOTE_VERSION_CONFLICT"}}`.
401 — нет действующего JWT или неверный вход; 403 — неподходящая роль или блокировка;
404 — ресурс отсутствует или принадлежит другому мероприятию; 409 — конфликт состояния,
версии, лимита или ограничения БД; 422 — невалидный ввод; 502/503 — проблема YouTube.


Поиск не требует ключа: сервер вызывает yt-dlp в режиме поиска по публичному
YouTube, без загрузки медиа. Результат содержит external_id, title, uploader,
duration_ms, artwork_url, permalink_url и embed_url. Для добавления отправьте
`{"external_id":"M7lc1UVf-VE"}`; сервер перепроверяет видео через YouTube oEmbed.
Длительность может быть доступна в выдаче, но oEmbed не возвращает её для сохранения.
Если встраивание ограничено, используется ссылка на страницу видео.
