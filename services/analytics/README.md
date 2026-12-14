# TASKFLOW Analytics

Микросервис состоит из FastAPI API и Redis Streams worker. Оба контейнера собираются из этого каталога. PHP-модуль в `modules/analytics/` записывает сырые события в таблицу `analytics_action_log` и публикует их в Redis.

## Переменные окружения

Сервис читает `.env` из `services/analytics/` или переменные Docker Compose:

| Переменная | Назначение |
| --- | --- |
| `MYSQL_DSN` | Асинхронный DSN MySQL 8, например `mysql+aiomysql://analytics:secret@mysql:3306/crm`. Учётной записи нужны права чтения таблиц CRM и записи в `analytics_*`. |
| `REDIS_URL` | Redis 7, например `redis://cache:6379/0`. |
| `PHP_API_URL` | Базовый URL PHP API для `PHPClient`. |
| `JWT_ALGORITHM` | Алгоритм JWT, по умолчанию `RS256`. |
| `JWT_PUBLIC_KEY_PATH` / `JWT_PUBLIC_KEY` | Публичный ключ для асимметричной подписи. |
| `JWT_SECRET` | Секрет для HMAC-подписи, если выбран алгоритм HS*. |
| `JWT_ISSUER` / `JWT_AUDIENCE` | Необязательные проверки issuer и audience. |
| `ANALYTICS_REDIS_STREAM` | Имя потока событий, по умолчанию `analytics:events`. |
| `ANALYTICS_REDIS_GROUP` / `ANALYTICS_REDIS_CONSUMER` | Consumer group и имя consumer. |
| `ANALYTICS_CACHE_TTL` | TTL Redis-кэша GET-ответов в секундах, по умолчанию 300. |
| `LOG_LEVEL` | Уровень логирования. |

Схема аналитики создаётся Yii2-миграциями, а не при старте Python-сервиса:

```powershell
php yii migrate
```

## Запуск

В корне репозитория задайте `ANALYTICS_MYSQL_DSN`, затем запустите сервисы:

```powershell
docker compose up -d --build analytics-api analytics-worker
```

Nginx проксирует `/api/analytics/` в `analytics-api:8000`. Swagger: `/api/analytics/docs`, OpenAPI: `/api/analytics/openapi.json`, проверка состояния: `/api/analytics/health`.

## Команды

```powershell
python -m app.worker
python scripts/rebuild_analytics.py
python scripts/calculate_ktu.py --project-id=41
python scripts/calculate_ktu.py --all
```

Для полного набора тестов и проверок из этого каталога:

```powershell
python -m pytest --cov=app --cov-report=term-missing
ruff check .
ruff format --check .
mypy app
```

Дополнительное описание: [`architecture.md`](../../docs/modules/analytics/architecture.md), [`api.md`](../../docs/modules/analytics/api.md), [`events.md`](../../docs/modules/analytics/events.md), [`calculations.md`](../../docs/modules/analytics/calculations.md), [`worker.md`](../../docs/modules/analytics/worker.md).
