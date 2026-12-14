# События Analytics

События хранятся в `analytics_action_log` с полями `user_id`, `action_type`, `entity_type`, `entity_id`, `project_id`, `board_id`, `company_id`, JSON `metadata` и временем события. PHP публикует в Redis ссылочные поля `action_log_id`, `event_type` и JSON `payload`.

## Подписки PHP

| Область | Доменные события | Тип действия в журнале |
| --- | --- | --- |
| Задачи | `TaskCreatedEvent`, `TaskMovedToColumnEvent`, `TaskAssignedEvent`, `TaskUpdatedEvent`, `TaskSoftDeletedEvent`, `TaskRestoredEvent` | `task.created`, `task.moved`, `task.assigned`, `task.updated`, `task.deleted`, `task.restored` |
| Комментарии и стикеры | `CommentAddedEvent`, `CommentUpdatedEvent`, `StickerAttachedToTaskEvent` | `comment.added`, `comment.updated`, `task.sticker_attached` |
| Учёт времени | `TimerStartedEvent`, `TimerStoppedEvent`, `IntervalLoggedEvent` | `timer.started`, `timer.stopped`, `interval.logged` |
| Проекты и доски | `ProjectCreatedEvent`, `ProjectMemberAddedEvent`, `ProjectMemberRemovedEvent`, `BoardCreatedEvent`, `InvitationAcceptedEvent` | `project.created`, `project.member_added`, `project.member_removed`, `board.created`, `project.invitation_accepted` |
| Компании | `CompanyCreatedEvent`, `CompanyMemberAddedEvent`, `CompanyMemberRemovedEvent`, `CompanyInvitationAcceptedEvent` | `company.created`, `company.member_added`, `company.member_removed`, `company.invitation_accepted` |

Для задач metadata содержит доступные на момент события идентификаторы колонок, назначенного пользователя, признак финальной колонки, изменения, данные стикера или интервала времени. Поля `complexity` и `difficulty` добавляются, если они присутствуют в схеме core-таблицы.

## Повторная обработка

Worker обрабатывает записи через consumer group. Некорректный JSON или неизвестный тип подтверждается и записывается в лог, чтобы не блокировать поток. Ошибка БД/расчёта оставляет сообщение неподтверждённым. Повтор безопасен: worker запускает идемпотентный пересчёт производных таблиц по сохранённому action log.
