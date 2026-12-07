# Развёртывание Track Vote

Контрольная работа № 3. Сценарий рассчитан на Linux-хост с Docker Engine и Docker
Compose либо на Linux-окружение Docker Desktop. Для подготовки секретов и проверки
нужны OpenSSL и Python 3.12. Стандартный `compose.yaml` используется для разработки.

## Запуск

Выполняйте команды из корня репозитория.

```sh
sh deploy/bootstrap.sh
docker compose -f compose.deploy.yaml up -d --build --wait
python3 deploy/smoke.py
```

Первая команда нужна один раз для каждого стенда. Она создаёт сертификат TLS на
90 дней с SAN для `localhost` и `127.0.0.1`, а также три случайных пароля в
игнорируемом Git каталоге `deploy/.secrets` с правами `0700`. Установщик сохраняет
существующий каталог при повторном запуске. Имя первого администратора — `admin`,
начальный пароль хранится в `deploy/.secrets/admin_password`. JWT-ключ создаётся
при запуске API и хранится в отдельном томе.

Swagger доступен по `https://127.0.0.1:8443/docs`. Проверка через терминал использует
локальный сертификат как доверенный файл.

```sh
curl --cacert deploy/.secrets/tls.crt https://127.0.0.1:8443/health/ready
```

Порт можно поменять через `TRACK_VOTE_TLS_PORT`. Отдельному стенду задайте уникальное
имя Compose через `-p`, другой порт и свой каталог `TRACK_VOTE_SECRETS_DIR`.
Остановка через `docker compose -f compose.deploy.yaml down` сохраняет данные и JWT-ключ.

Если Docker сообщает, что стандартные пулы адресов исчерпаны, добавьте локальный
Compose-файл с двумя свободными подсетями. На проверенном стенде такой файл уже
создан в `deploy/.secrets/compose.networks.yaml`. Для этого стенда добавляйте его
вторым аргументом `-f` к командам Compose.

```sh
docker compose -f compose.deploy.yaml -f deploy/.secrets/compose.networks.yaml up -d --wait
```

## Права и сеть

Nginx принимает HTTPS на loopback-интерфейсе и передаёт запросы FastAPI во внутренней
сети. У FastAPI и PostgreSQL нет опубликованных портов. PostgreSQL доступен в отдельной
внутренней сети. FastAPI имеет исходящий доступ для поиска по YouTube. Контейнеры
FastAPI и Nginx запускаются от непривилегированных пользователей, с корневой
файловой системой только для чтения и без Linux capabilities. PostgreSQL инициализирует
владельца базы и отдельную роль приложения с правами чтения и записи данных без права
DDL в схеме. Файлы секретов монтируются только для чтения.

## Наблюдение и восстановление

```sh
docker compose -f compose.deploy.yaml ps
docker compose -f compose.deploy.yaml logs --tail=50 gateway api db
docker stats --no-stream $(docker compose -f compose.deploy.yaml ps -q)
```

`/health/live` проверяет процесс API, а `/health/ready` проверяет соединение с БД,
доступность схемы и наличие администратора. При недоступности БД readiness возвращает
HTTP 503. Compose проверяет PostgreSQL, API и путь через Nginx. Healthcheck показывает
состояние, а политика `unless-stopped` перезапускает завершившийся процесс. Логи
ротируются по 10 МБ с хранением трёх файлов на контейнер.

Создайте резервную копию БД. Сохраняйте дамп, каталог секретов и JWT-ключ в защищённом
хранилище с раздельным доступом.

```sh
umask 077
docker compose -f compose.deploy.yaml exec -T db \
  pg_dump -U track_vote_owner -d track_vote -Fc > track-vote.dump
```

Для пробного восстановления используйте отдельную пустую базу. Убедитесь, что
имя базы свободно. Следующая команда оставляет её для проверки.

```sh
docker compose -f compose.deploy.yaml exec -T db \
  createdb -U track_vote_owner track_vote_restore_check
docker compose -f compose.deploy.yaml exec -T db \
  pg_restore -U track_vote_owner -d track_vote_restore_check --exit-on-error < track-vote.dump
```

Для обновления сначала сделайте резервную копию и проверьте версии и миграции на
отдельном стенде. Затем пересоберите API с обновлённым базовым образом и запустите
проверку HTTPS. Предыдущий образ и проверенный дамп позволяют восстановить систему
при неудачном обновлении.

## Публикация на выделенном сервере

Для публичного запуска понадобятся домен, сертификат доверенного центра, правила
брандмауэра с открытым HTTPS и административный доступ по SSH только с доверенных
адресов. На Linux фильтруйте опубликованные порты с учётом правил Docker, например
через `DOCKER-USER` при использовании iptables. Для автоматических уведомлений
добавьте внешний HTTPS-мониторинг и проверку метрик хоста. Отказоустойчивый вариант
требует как минимум внешнего хранилища резервных копий и отдельного отказоустойчивого
PostgreSQL. Этот стенд рассчитан на один узел.

### Миграция календаря для существующей базы

Перед запуском новой версии примените `database/migration_event_calendar.sql`
от имени владельца базы. Скрипт можно выполнить повторно. Он добавляет
календарные поля и признак автоматического раунда, сохраняя прежние записи.

```sh
docker compose -f compose.deploy.yaml exec -T db \
  psql -v ON_ERROR_STOP=1 -U track_vote_owner -d track_vote \
  < database/migration_event_calendar.sql
```

Используйте обычный набор Compose-файлов вашего стенда. Новая база получает
те же поля из `database/schema.sql`.
