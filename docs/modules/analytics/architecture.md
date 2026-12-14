# Архитектура Analytics

## Контекст компонентов

```plantuml
@startuml
skinparam componentStyle rectangle

actor "Клиент" as client
component "Nginx" as nginx
component "Yii2 CRM" as crm {
  component "GlobalEventDispatcher" as dispatcher
  component "Analytics listeners" as listeners
  component "AnalyticsEventRecorder" as recorder
}
database "MySQL 8\nCRM + analytics_*" as mysql
queue "Redis 7\nanalytics:events" as redis
component "Python analytics-worker" as worker {
  component "EventProcessor" as processor
  component "RebuildService + calculators" as calculators
}
component "Python FastAPI" as api

client --> nginx : REST / JWT
nginx --> api : /api/analytics/*
crm --> dispatcher
dispatcher --> listeners : 21 domain events
listeners --> recorder
recorder --> mysql : save raw event first
recorder --> redis : publish notification
worker --> redis : XREADGROUP / XACK
worker --> mysql : read action log\nwrite derived metrics
api --> mysql : read raw + materialized data
api --> redis : response cache\n(cache failure falls back to MySQL)
@enduml
```

## Поток событий и API

```plantuml
@startuml
actor "Пользователь CRM" as user
participant "Yii2 domain" as domain
participant "Analytics listener" as listener
database "MySQL" as mysql
queue "Redis Stream" as redis
participant "Python worker" as worker
participant "RebuildService" as rebuild
participant "FastAPI" as api

domain -> listener : domain event
listener -> mysql : INSERT analytics_action_log
mysql --> listener : action_log_id
listener -> redis : XADD action_log_id + payload
redis -> worker : XREADGROUP
worker -> rebuild : process supported event
rebuild -> mysql : read action log + core tables
rebuild -> mysql : idempotent upsert derived rows
worker -> redis : XACK after successful commit

user -> api : GET /api/analytics/* + JWT
api -> redis : lookup response cache
alt cache miss or Redis unavailable
  api -> mysql : query analytics/core tables
  mysql --> api : response data
  api -> redis : cache response when available
end
api --> user : item / items / error DTO
@enduml
```

## Компоненты и поток данных

1. `modules/analytics/Module.php` подписывает PHP-модуль на доменные события tasks, projects и company.
2. Listener формирует нормализованное событие. `AnalyticsEventRecorder` сохраняет его в `analytics_action_log`.
3. После успешной записи `RedisEventPublisher` отправляет JSON-сообщение в `analytics:events`. Недоступность Redis не отменяет сохранённую запись.
4. `analytics-worker` читает Redis Streams через consumer group, обрабатывает сообщения и подтверждает только обработанные или некорректные сообщения. Временная ошибка оставляет сообщение для повтора.
5. `RebuildService` пересчитывает материализованные таблицы из action log и текущих данных проекта. MySQL advisory lock защищает пересчёт от параллельного запуска в разных процессах.
6. FastAPI читает аналитические таблицы и справочные данные; Nginx направляет `/api/analytics/` в API.

Если PHP не смог опубликовать Redis-сообщение, action log уже сохранён в MySQL. При восстановлении подключения Worker пересобирает производные данные из action log, поэтому такая запись не теряется.

## Хранилища

MySQL содержит пять таблиц: `analytics_action_log`, `analytics_task_dwell_time`, `analytics_user_task_load`, `analytics_ktu_records` и `analytics_summary`. Yii2-миграции создают таблицы; Python ORM использует ту же схему.

Redis используется для потока событий и короткоживущего кэша GET-ответов. Кэш ключуется по URL, параметрам запроса и хэшу токена. При недоступном Redis чтение идёт напрямую из MySQL; health сообщает `degraded`. Worker повторяет подключение с увеличивающейся задержкой.

## Безопасность

FastAPI проверяет подпись, срок действия, issuer и audience JWT (issuer/audience настраиваются). Системные endpoints и rebuild требуют роли администратора из JWT или `user_roles`/`roles`. Токен не включается в открытый вид в ключ кэша.

## Docker

`services/analytics/Dockerfile` используется двумя Compose-сервисами: `analytics-api` и `analytics-worker`. Nginx передаёт `Authorization`, `Host`, `X-Real-IP` и forwarding-заголовки. MySQL DSN должен указывать на базу с core-таблицами и миграциями Analytics.
