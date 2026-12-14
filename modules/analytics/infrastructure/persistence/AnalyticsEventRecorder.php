<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\persistence;

use DateTimeImmutable;
use modules\analytics\infrastructure\queue\RedisEventPublisher;
use Yii;
use yii\db\JsonExpression;

final class AnalyticsEventRecorder
{
    public function __construct(private RedisEventPublisher $publisher)
    {
    }

    /** @param array<string, mixed> $metadata */
    public function record(
        string $actionType,
        string $entityType,
        int $entityId,
        int $userId,
        array $metadata = [],
        ?int $projectId = null,
        ?int $boardId = null,
        ?int $companyId = null,
        ?DateTimeImmutable $occurredAt = null,
    ): void {
        $action = new ActionLogAR();
        $action->user_id = max(0, $userId);
        $action->action_type = $actionType;
        $action->entity_type = $entityType;
        $action->entity_id = max(0, $entityId);
        $action->project_id = $projectId;
        $action->board_id = $boardId;
        $action->company_id = $companyId;
        $action->metadata = new JsonExpression($metadata);
        $action->created_at = ($occurredAt ?? new DateTimeImmutable())->format('Y-m-d H:i:s');

        if (!$action->save()) {
            throw new \RuntimeException('Could not save analytics action log');
        }

        $event = $action->getAttributes();
        $event['metadata'] = $metadata;
        $this->publisher->publish($event);
    }

    /** @return array<string, mixed> */
    public function taskContext(int $taskId): array
    {
        if ($taskId < 1) {
            return [];
        }

        $schema = Yii::$app->db->getTableSchema('{{%tasks}}');
        $optionalColumns = array_values(array_filter(
            ['complexity', 'difficulty'],
            static fn (string $column): bool => $schema !== null && $schema->getColumn($column) !== null,
        ));
        $optionalFields = $optionalColumns === []
            ? ''
            : ', t.' . implode(', t.', $optionalColumns);

        return Yii::$app->db->createCommand(
            'SELECT t.board_id, b.project_id, t.column_id, t.assigned_to, t.created_by, c.is_final'
                . $optionalFields . '
             FROM {{%tasks}} t
             LEFT JOIN {{%board}} b ON b.id = t.board_id
             LEFT JOIN {{%board_columns}} c ON c.id = t.column_id
             WHERE t.id = :taskId',
            [':taskId' => $taskId],
        )->queryOne() ?: [];
    }

    public function projectForBoard(int $boardId): ?int
    {
        if ($boardId < 1) {
            return null;
        }

        $projectId = Yii::$app->db->createCommand(
            'SELECT project_id FROM {{%board}} WHERE id = :boardId',
            [':boardId' => $boardId],
        )->queryScalar();

        return $projectId === false ? null : (int)$projectId;
    }

    public function columnIsFinal(int $columnId): bool
    {
        if ($columnId < 1) {
            return false;
        }

        return (bool)Yii::$app->db->createCommand(
            'SELECT is_final FROM {{%board_columns}} WHERE id = :columnId',
            [':columnId' => $columnId],
        )->queryScalar();
    }

    /** @return array<string, mixed> */
    public function stickerContext(int $stickerId): array
    {
        if ($stickerId < 1) {
            return [];
        }

        return Yii::$app->db->createCommand(
            'SELECT name, data FROM {{%stickers}} WHERE id = :stickerId',
            [':stickerId' => $stickerId],
        )->queryOne() ?: [];
    }

    public static function value(object $event, string $method, mixed $default = null): mixed
    {
        return method_exists($event, $method) ? $event->{$method}() : $default;
    }

    public static function id(mixed $value): ?int
    {
        if (is_object($value) && method_exists($value, 'getValue')) {
            $value = $value->getValue();
        }

        return is_numeric($value) ? (int)$value : null;
    }

    public static function date(mixed $value): ?DateTimeImmutable
    {
        if ($value instanceof DateTimeImmutable) {
            return $value;
        }

        return $value instanceof \DateTimeInterface
            ? DateTimeImmutable::createFromInterface($value)
            : null;
    }
}
