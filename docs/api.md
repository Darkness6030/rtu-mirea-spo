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
| GET /events/{eid}/soundcloud/search?q=… | Сессия: до 10 результатов поиска SoundCloud на страницу (page 1–5) |
| GET /events/{eid}/youtube/search?q=… | Сессия: до 10 результатов поиска YouTube по названию или исполнителю |
| GET, POST /events/{eid}/tracks | Сессия: список, добавление по provider (soundcloud или youtube) и external_id |
| PUT /events/{eid}/tracks/{tid} | Владелец: display_title и status (active или hidden) |
| GET, POST /events/{eid}/rounds | Сессия: список; владелец: черновик с title и track_ids |
| POST /events/{eid}/rounds/{rid}/state/{target} | Владелец: открыть или закрыть раунд |
| GET /events/{eid}/rounds/{rid}/cards | Сессия: карточки, ссылка на источник и embed_url, свой голос и версия |
| POST /events/{eid}/rounds/{rid}/cards/{cid}/exclude | Владелец: исключить карточку с reason |
| PUT /events/{eid}/rounds/{rid}/cards/{cid}/vote | Участник: value и version для своего голоса |
| PUT /events/{eid}/rounds/{rid}/cards/{cid}/votes/{pid} | Владелец: исправить существующий голос с reason |
| GET /events/{eid}/rounds/{rid}/results | Владелец: открытый или закрытый раунд; гость с JWT: закрытый |
| GET /events/{eid}/rounds/{rid}/playlist | Владелец: треки с баллом больше 0 в порядке рейтинга |

29 операций на 23 путях. PUT использует полный набор редактируемых полей. Архивирование,
отзыв, скрытие и отмена сохраняют историю. Создание ресурсов обычно возвращает 201,
чтение и изменение — 200. Повторное предложение возвращает тот же UUID.

Клиент создаёт криптографически случайный ключ открытия длиной 32–150 символов
и хранит его в браузерной сессии. Повтор с тем же ключом не расходует переход.
Полученный токен приглашения передаётся через заголовок API, а не в URL запроса.
Повтор регистрации с действующим пропуском выдаёт JWT тому же участнику.

Первый голос: `{"value":"like","version":0}`. Правка передаёт последнюю известную версию.
Допустимы like, dislike, void. Повтор того же значения возвращает текущий голос;
другая оценка с устаревшей версией даёт 409. В очереди клиент использует карточки
с vote=null или vote=void. Для плеера возвращается embed_url: виджет SoundCloud или iframe YouTube. permalink_url ведёт на страницу трека.

Формат ошибок приложения: `{"error":{"code":"VOTE_VERSION_CONFLICT"}}`.
401 — нет действующего JWT или неверный вход; 403 — неподходящая роль или блокировка;
404 — ресурс отсутствует или принадлежит другому мероприятию; 409 — конфликт состояния,
версии, лимита или ограничения БД; 422 — невалидный ввод; 502/503/504 — проблема SoundCloud или YouTube.


Поиск не требует ключей: сервер вызывает yt-dlp в режиме поиска по публичному
SoundCloud или YouTube, без загрузки медиа. Результат содержит provider, external_id,
title, uploader, duration_ms, artwork_url, permalink_url и embed_url.
Для добавления отправьте `{"provider":"soundcloud","external_id":"88335161"}`
или `{"provider":"youtube","external_id":"M7lc1UVf-VE"}` (provider по умолчанию youtube).
Сервер перепроверяет трек: SoundCloud через yt-dlp, YouTube через oEmbed. Неверный ID даёт
422 `INVALID_TRACK_ID`. Если встраивание ограничено, используется ссылка на страницу трека.

Плейлист повторяет порядок результатов (балл, затем число лайков) и содержит только
треки с баллом больше 0. Для черновика раунда возвращается 409 `RESULTS_NOT_AVAILABLE`.
