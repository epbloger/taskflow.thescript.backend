<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\listener;

use modules\analytics\infrastructure\persistence\AnalyticsEventRecorder as Recorder;
use modules\tasks\domain\event\CommentAddedEvent;
use modules\tasks\domain\event\CommentUpdatedEvent;
use modules\tasks\domain\event\IntervalLoggedEvent;
use modules\tasks\domain\event\StickerAttachedToTaskEvent;
use modules\tasks\domain\event\TaskAssignedEvent;
use modules\tasks\domain\event\TaskCreatedEvent;
use modules\tasks\domain\event\TaskMovedToColumnEvent;
use modules\tasks\domain\event\TaskRestoredEvent;
use modules\tasks\domain\event\TaskSoftDeletedEvent;
use modules\tasks\domain\event\TaskUpdatedEvent;
use modules\tasks\domain\event\TimerStartedEvent;
use modules\tasks\domain\event\TimerStoppedEvent;

final class TaskAnalyticsListener
{
    public function __construct(private Recorder $recorder)
    {
    }

    public function handle(object $event): void
    {
        $taskId = Recorder::id(Recorder::value($event, 'getTaskId'))
            ?? Recorder::id(Recorder::value($event, 'getAggregateId'))
            ?? 0;
        $context = $this->recorder->taskContext($taskId);
        $occurredAt = Recorder::date(Recorder::value($event, 'getOccurredAt'));
        $metadata = ['task_id' => $taskId];

        if ($event instanceof TaskCreatedEvent) {
            $columnId = (int)($context['column_id'] ?? 0);
            $metadata += [
                'column_id' => $columnId,
                'assigned_to' => $context['assigned_to'] ?? null,
                'is_final' => (bool)($context['is_final'] ?? $this->recorder->columnIsFinal($columnId)),
                'complexity' => $context['complexity'] ?? null,
                'difficulty' => $context['difficulty'] ?? null,
            ];
            $this->write('task.created', 'task', $taskId, Recorder::id($event->getCreatedBy()) ?? 0, $metadata, $context, $occurredAt);
            return;
        }

        if ($event instanceof TaskMovedToColumnEvent) {
            $newColumn = $event->getNewColumnId();
            $metadata += [
                'old_column_id' => $event->getOldColumnId(),
                'new_column_id' => $newColumn,
                'is_final' => $this->recorder->columnIsFinal($newColumn),
                'assigned_to' => $context['assigned_to'] ?? null,
                'complexity' => $context['complexity'] ?? null,
                'difficulty' => $context['difficulty'] ?? null,
            ];
            $actorId = $event->getMovedBy() ?? Recorder::id($context['created_by'] ?? null) ?? 0;
            $this->write('task.moved', 'task', $taskId, $actorId, $metadata, $context, $occurredAt);
            return;
        }

        if ($event instanceof TaskAssignedEvent) {
            $metadata += [
                'old_assignee_id' => $event->getOldAssigneeId(),
                'new_assignee_id' => $event->getNewAssigneeId(),
                'assigned_to' => $event->getNewAssigneeId(),
                'is_final' => (bool)($context['is_final'] ?? false),
            ];
            $this->write('task.assigned', 'task', $taskId, $event->getAssignedBy(), $metadata, $context, $occurredAt);
            return;
        }

        if ($event instanceof TaskUpdatedEvent) {
            $metadata['changed_fields'] = $event->getChangedFields();
            $this->write('task.updated', 'task', $taskId, $event->getUpdatedBy(), $metadata, $context, $occurredAt);
            return;
        }

        if ($event instanceof TaskSoftDeletedEvent) {
            $metadata['deleted_by'] = $event->getDeletedBy();
            $this->write('task.deleted', 'task', $taskId, $event->getDeletedBy(), $metadata, $context, $occurredAt);
            return;
        }

        if ($event instanceof TaskRestoredEvent) {
            $metadata += [
                'restored_by' => $event->getRestoredBy(),
                'column_id' => (int)($context['column_id'] ?? 0),
                'is_final' => (bool)($context['is_final'] ?? false),
            ];
            $this->write('task.restored', 'task', $taskId, $event->getRestoredBy(), $metadata, $context, $occurredAt);
            return;
        }

        if ($event instanceof CommentAddedEvent || $event instanceof CommentUpdatedEvent) {
            $commentId = $event->getCommentId();
            $action = $event instanceof CommentAddedEvent ? 'comment.added' : 'comment.updated';
            $this->write($action, 'comment', $commentId, $event->getUserId(), $metadata + ['comment_id' => $commentId], $context, $occurredAt);
            return;
        }

        if ($event instanceof StickerAttachedToTaskEvent) {
            $sticker = $this->recorder->stickerContext($event->getStickerId());
            $metadata += [
                'sticker_id' => $event->getStickerId(),
                'sticker_name' => $sticker['name'] ?? null,
                'sticker_data' => $sticker['data'] ?? null,
                'attached_by' => $event->getAttachedBy(),
            ];
            $this->write('task.sticker_attached', 'task', $taskId, $event->getAttachedBy(), $metadata, $context, $occurredAt);
            return;
        }

        if ($event instanceof TimerStartedEvent || $event instanceof TimerStoppedEvent || $event instanceof IntervalLoggedEvent) {
            $action = match (true) {
                $event instanceof TimerStartedEvent => 'timer.started',
                $event instanceof TimerStoppedEvent => 'timer.stopped',
                default => 'interval.logged',
            };
            $startedAt = Recorder::value($event, 'getStartedAt');
            $stoppedAt = Recorder::value($event, 'getStoppedAt');
            $metadata += [
                'interval_id' => Recorder::value($event, 'getIntervalId'),
                'duration_seconds' => Recorder::value($event, 'getDuration'),
                'started_at' => $startedAt instanceof \DateTimeInterface ? $startedAt->format(DATE_ATOM) : null,
                'stopped_at' => $stoppedAt instanceof \DateTimeInterface ? $stoppedAt->format(DATE_ATOM) : null,
            ];
            $intervalId = (int)($metadata['interval_id'] ?? $taskId);
            $userId = Recorder::id(Recorder::value($event, 'getUserId')) ?? 0;
            $this->write($action, 'task_time_interval', $intervalId, $userId, $metadata, $context, $occurredAt);
        }
    }

    /**
     * @param array<string, mixed> $metadata
     * @param array<string, mixed> $context
     */
    private function write(
        string $action,
        string $entityType,
        int $entityId,
        int $userId,
        array $metadata,
        array $context,
        ?\DateTimeImmutable $occurredAt,
    ): void {
        $this->recorder->record(
            $action,
            $entityType,
            $entityId,
            $userId,
            $metadata,
            isset($context['project_id']) ? (int)$context['project_id'] : null,
            isset($context['board_id']) ? (int)$context['board_id'] : null,
            null,
            $occurredAt,
        );
    }
}
