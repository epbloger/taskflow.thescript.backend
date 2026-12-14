<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\migrations;

use yii\db\Migration;

final class m261215_000002_create_analytics_task_dwell_time_table extends Migration
{
    public function safeUp(): void
    {
        $this->createTable('{{%analytics_task_dwell_time}}', [
            'id' => $this->bigPrimaryKey()->unsigned(),
            'task_id' => $this->integer()->unsigned()->notNull(),
            'column_id' => $this->integer()->unsigned()->notNull(),
            'project_id' => $this->integer()->unsigned()->notNull(),
            'board_id' => $this->integer()->unsigned()->notNull(),
            'entered_at' => $this->dateTime()->notNull(),
            'left_at' => $this->dateTime()->null(),
            'dwell_seconds' => $this->integer()->unsigned()->null(),
            'user_id' => $this->bigInteger()->null(),
        ]);
        $this->createIndex('idx-analytics_dwell-task', '{{%analytics_task_dwell_time}}', 'task_id');
        $this->createIndex('idx-analytics_dwell-column_entered', '{{%analytics_task_dwell_time}}', ['column_id', 'entered_at']);
        $this->createIndex('uq-analytics_dwell-task_column_entered', '{{%analytics_task_dwell_time}}', ['task_id', 'column_id', 'entered_at'], true);
    }

    public function safeDown(): void
    {
        $this->dropTable('{{%analytics_task_dwell_time}}');
    }
}
