# Интеграция интерфейса и API

Контрольная работа № 4, практическое занятие № 21. FastAPI отдаёт приложение
на `/` и ресурсы на `/assets/`. JavaScript обращается к `/api/v1` на том
же источнике. Для локальной проверки используйте обычный Compose или TLS-стенд
из [инструкции развёртывания](deployment.md). Swagger доступен на `/docs`.

| Сценарий | Запросы |
|---|---|
| Вход, выход | `POST /auth/admin`, `POST /auth/logout` |
| События | `GET`, `POST /events`, `GET`, `PUT /events/{id}`, `POST /events/{id}/state/{state}` |
| Приглашения | `GET`, `POST /events/{id}/invites`, `PUT`, `DELETE /events/{id}/invites/{id}`, `POST /invites/open`, `POST /auth/join` |
| Гости | `GET /events/{id}/participants`, `PUT /events/{id}/participants/{id}` |
| Профиль гостя | `GET`, `PUT /events/{id}/profile` |
| Треки | `GET /events/{id}/youtube/search`, `GET`, `POST /events/{id}/tracks`, `PUT /events/{id}/tracks/{id}` |
| Раунды | `GET`, `POST /events/{id}/rounds`, `POST /events/{id}/rounds/{id}/state/{state}` |
| Исключение карточки | `POST /events/{id}/rounds/{rid}/cards/{cid}/exclude` |
| Голосование | `GET …/cards`, `PUT …/cards/{id}/vote`, `GET …/results` |

`frontend/api.js` отвечает за JSON, заголовок Bearer и сообщения об ошибках.
`frontend/app.js` хранит состояние текущего мероприятия и раунда. Независимые
чтения выполняются параллельно. Смена мероприятия отменяет поиск, а номер
загрузки защищает экран от устаревших ответов. Действия блокируют свою кнопку
на время запроса. Для изменения голоса клиент отправляет его версию и
перечитывает данные при конфликте. Открытие приглашения использует
идемпотентный ключ, хранящийся в текущей вкладке.

JWT хранится в `sessionStorage` и передаётся только в авторизационном заголовке
к API. Ссылка приглашения использует фрагмент URL, а API получает токен через
заголовок. Пользовательские поля выводятся через DOM как текст. Сторонний
плеер загружается по действию пользователя и закрывается при смене раунда.

## Развёртывание на сервере

Сервер использует `compose.deploy.yaml` вместе с `compose.fyvessa.yaml`.
Последний включает API на `127.0.0.1:18443` и оставляет внутренний Nginx
в отдельном профиле. Доступ извне обеспечивает системный Nginx.
На сервере прямые запросы к YouTube не проходят. Для поиска и получения
метаданных установлен `TRACK_VOTE_YOUTUBE_PROXY` в локальном `.env`. Параметр
действует только на запросы YouTube. Приём запросов браузера, API и соединение
PostgreSQL используют прежние маршруты.


```sh
cd /srv/track-vote
docker compose -f compose.deploy.yaml -f compose.fyvessa.yaml up --build --wait
curl --fail https://130.49.151.132/health/ready
systemctl list-timers track-vote-acme.timer
```

Конфигурации Nginx, скрипт Certbot и systemd-таймер находятся в `deploy/fyvessa/`.
Для первичной установки подключите HTTP-конфигурацию, выпустите IP-сертификат
через `acme.sh issue`, подключите HTTPS-конфигурацию и включите таймер.
Каталог `/etc/letsencrypt-track-vote` содержит только сертификаты проекта.
Таймер проверяет продление раз в шесть часов и перезагружает Nginx после
фактической смены сертификата. Статус можно проверить через
`journalctl -u track-vote-acme.service`. Для пробного продления используйте
`acme.sh dry-run`.
