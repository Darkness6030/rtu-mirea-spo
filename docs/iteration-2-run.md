# Запуск второй итерации

## Docker Compose

Запустите Docker Desktop. Из корня проекта выполните одну команду:

```sh
docker compose up --build
```

Откройте http://127.0.0.1:8000/docs. Для первого входа используйте логин
`admin` и пароль из строки `Local administrator credentials` в выводе.
При желании задайте собственный первый пароль через `TRACK_VOTE_ADMIN_PASSWORD`
(от 12 символов). На существующих данных этот параметр пароль не меняет.
Для поиска SoundCloud и YouTube не нужны ключи. Контейнеру нужен сетевой доступ к ним.

Если том PostgreSQL уже создан предыдущей версией, один раз примените миграции.
Они сохраняют треки, раунды и голоса:

```sh
docker compose exec -T db psql -U track_vote -d track_vote -v ON_ERROR_STOP=1 < database/migration_youtube.sql
docker compose exec -T db psql -U track_vote -d track_vote -v ON_ERROR_STOP=1 < database/migration_soundcloud.sql
```

Без Docker примените эти же SQL-файлы через `psql "$DATABASE_URL"` к существующей базе.

Для фонового режима: `docker compose up -d --build`, пароль можно посмотреть
через `docker compose logs api`, пока сохранены логи первого запуска.
Остановить: `docker compose down`. Данные и ключ JWT лежат в именованных томах
и сохраняются. `docker compose down -v` удаляет оба тома и сбрасывает проект.
Если порт занят, задайте `TRACK_VOTE_PORT=8001` и откройте порт 8001.
API доступен только на localhost, PostgreSQL не публикует порт на хосте.
Это конфигурация для локальной разработки.

## Запуск без Docker

Требуются Python 3.12 и PostgreSQL 16. Выполнять из корня проекта.
Создайте отдельную пустую базу и задайте её URL через переменную окружения DATABASE_URL.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f database/schema.sql
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python -m backend.create_admin
python -m uvicorn backend.main:app
```

Откройте http://127.0.0.1:8000/docs. Войдите через POST /api/v1/auth/admin,
затем передайте access_token в Authorize. Развёртывание
должно хранить JWT_SECRET отдельно от исходников; смена ключа прекращает действие
прежних токенов и пропусков. Для интеграционных тестов создайте отдельную тестовую БД.

```sh
ruff check .
ruff format --check .
TEST_DATABASE_URL='<URL тестовой базы>' python -m pytest -q
```

Тесты создают случайную схему из database/schema.sql и удаляют её после проверки.
GitHub Actions поднимает PostgreSQL 16 и выполняет те же проверки. Отдельного
развёртывания в workflow нет.
