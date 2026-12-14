<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\queue;

use Redis;
use Throwable;
use Yii;

final class RedisEventPublisher
{
    /** @param array<string, mixed> $event */
    public function publish(array $event): void
    {
        $message = $this->message($event);
        $redis = null;

        try {
            $payload = json_encode($message, JSON_THROW_ON_ERROR);
            $redis = new Redis();
            $connected = $redis->connect(
                $_ENV['REDIS_HOST'] ?? '127.0.0.1',
                (int)($_ENV['REDIS_PORT'] ?? 6379),
                1.5,
            );

            if (!$connected) {
                throw new \RuntimeException('Could not connect to Redis');
            }

            $password = $_ENV['REDIS_PASSWORD'] ?? '';
            if ($password !== '') {
                $redis->auth($password);
            }

            $redis->xAdd(
                $_ENV['ANALYTICS_REDIS_STREAM'] ?? 'analytics:events',
                '*',
                [
                    'event_id' => (string)$message['event_id'],
                    'action_log_id' => (string)$message['action_log_id'],
                    'event_type' => (string)$message['event_type'],
                    'payload' => $payload,
                ],
            );
        } catch (Throwable $exception) {
            Yii::warning([
                'message' => 'Analytics event saved to MySQL; Redis publish failed and was written to the local fallback log',
                'error' => $exception->getMessage(),
                'event' => $message,
            ], 'analytics.fallback');
        } finally {
            if ($redis instanceof Redis) {
                try {
                    $redis->close();
                } catch (Throwable) {
                    // Closing a failed connection must not affect the CRM request.
                }
            }
        }
    }

    /** @param array<string, mixed> $event
     * @return array<string, mixed>
     */
    private function message(array $event): array
    {
        $metadata = $event['metadata'] ?? [];
        if (is_string($metadata)) {
            $decoded = json_decode($metadata, true);
            $metadata = is_array($decoded) ? $decoded : [];
        }

        return [
            'event_id' => (string)($event['id'] ?? ''),
            'action_log_id' => (int)($event['id'] ?? 0),
            'event_type' => (string)($event['action_type'] ?? ''),
            'entity_type' => (string)($event['entity_type'] ?? ''),
            'entity_id' => (int)($event['entity_id'] ?? 0),
            'user_id' => (int)($event['user_id'] ?? 0),
            'project_id' => isset($event['project_id']) ? (int)$event['project_id'] : null,
            'board_id' => isset($event['board_id']) ? (int)$event['board_id'] : null,
            'company_id' => isset($event['company_id']) ? (int)$event['company_id'] : null,
            'payload' => $metadata,
            'occurred_at' => $event['created_at'] ?? null,
        ];
    }
}
