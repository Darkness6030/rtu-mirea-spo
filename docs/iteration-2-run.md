# Запуск второй итерации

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
затем передайте access_token в Authorize. Для поисковых запросов потребуется
действующий SOUNDCLOUD_ACCESS_TOKEN зарегистрированного приложения. Развёртывание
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
