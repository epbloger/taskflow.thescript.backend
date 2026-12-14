# API Analytics

## Доступ и адреса

Базовый путь сервиса: `/api/analytics`. Каждый запрос, кроме `/health`, требует заголовок `Authorization: Bearer <JWT>`. Для системной аналитики и запуска rebuild пользователь должен иметь роль администратора. Swagger UI доступен по `/api/analytics/docs`, OpenAPI — по `/api/analytics/openapi.json`.

Период передаётся ISO-датами в query-параметрах `period_start` и `period_end`. Допустимы начало, конец или обе даты. Если начало позже конца или любая дата в будущем, API отвечает `400`. Неверный формат даты и ограничения пагинации проверяются FastAPI/Pydantic и отвечают `422`.

## Эндпоинты

| Метод и путь | Назначение | Период / параметры |
| --- | --- | --- |
| `GET /users/{userId}/summary` | Действия, нагрузка, проекты, компании и КТУ пользователя | `period_start`, `period_end` |
| `GET /users/{userId}/actions` | События пользователя | Период, `page` (от 1), `perPage` (1–100) |
| `GET /users/{userId}/task-load` | Дневные срезы нагрузки пользователя | Период |
| `GET /users/{userId}/projects` | Активные проекты и число досок | Период |
| `GET /users/{userId}/companies` | Компании пользователя и его роли | Период |
| `GET /projects/{projectId}/summary` | Сводка проекта | Период |
| `GET /projects/{projectId}/dwell-time` | Среднее время в колонках проекта | Период |
| `GET /projects/{projectId}/ktu` | КТУ участников проекта | Период |
| `GET /boards/{boardId}/summary` | Сводка доски | Период |
| `GET /boards/{boardId}/dwell-time` | Среднее время в колонках доски | Период |
| `GET /companies/{companyId}/summary` | Сводка компании | Период |
| `GET /companies/{companyId}/members` | Участники и их активность | Период |
| `GET /system/summary` | Глобальная сводка; только администратор | Период |
| `GET /system/actions` | Системные события; только администратор | Период, `page`, `perPage` (1–100) |
| `GET /ktu/projects/{projectId}` | КТУ участников по проекту | Период |
| `GET /ktu/users/{userId}` | КТУ пользователя по проектам | Период |
| `POST /rebuild` | Асинхронно поставить rebuild в очередь; только администратор | JSON: `project_id`, `period_start`, `period_end` |
| `GET /health` | Состояние MySQL и Redis | Нет |

## Примеры

```http
GET /api/analytics/users/1042/actions?period_start=2026-11-01&period_end=2026-11-30&page=2&perPage=25
Authorization: Bearer <JWT>
```

Ответ со списком и пагинацией:

```json
{
  "items": [
    {
      "id": 8731,
      "userId": 1042,
      "actionType": "task.moved",
      "entityType": "task",
      "entityId": 3901,
      "projectId": 51,
      "boardId": 82,
      "companyId": null,
      "metadata": {"old_column_id": 9, "new_column_id": 10},
      "createdAt": "2026-11-12T14:30:00"
    }
  ],
  "meta": {"page": 2, "perPage": 25, "total": 61}
}
```

Ответы со сводными объектами используют `item`; обычные коллекции — `items`. Для dwell time финальная колонка возвращается с `avgDwellSeconds: null` и `avgDwellHuman: "final"`:

```json
{
  "items": [
    {"columnId": 10, "columnName": "В работе", "avgDwellSeconds": 7200, "avgDwellHuman": "2 hours", "taskCount": 3},
    {"columnId": 11, "columnName": "Готово", "avgDwellSeconds": null, "avgDwellHuman": "final", "taskCount": 3}
  ]
}
```

Ошибки возвращаются в формате `{"error":{"code":<HTTP-код>,"message":"...","details":...}}`. Отсутствующая сущность даёт `404`, неверная авторизация — `401`, недостаточная роль — `403`, недоступная MySQL — `503`. При недоступном Redis чтение идёт напрямую из MySQL; health сообщает `degraded`. Пустой результат за период — успешный `200` с пустым `items` либо нулевыми значениями сводки.
