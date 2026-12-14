<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\migrations;

use yii\db\Migration;

final class m261215_000006_drop_task_dwell_unique_constraint extends Migration
{
    public function safeUp(): void
    {
        $this->dropIndex('uq-analytics_dwell-task_column_entered', '{{%analytics_task_dwell_time}}');
    }

    public function safeDown(): void
    {
        $this->createIndex(
            'uq-analytics_dwell-task_column_entered',
            '{{%analytics_task_dwell_time}}',
            ['task_id', 'column_id', 'entered_at'],
            true,
        );
    }
}
