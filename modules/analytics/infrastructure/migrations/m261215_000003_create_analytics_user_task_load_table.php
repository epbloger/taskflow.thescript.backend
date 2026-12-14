<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\migrations;

use yii\db\Migration;

final class m261215_000003_create_analytics_user_task_load_table extends Migration
{
    public function safeUp(): void
    {
        $this->createTable('{{%analytics_user_task_load}}', [
            'id' => $this->bigPrimaryKey()->unsigned(),
            'user_id' => $this->bigInteger()->notNull(),
            'project_id' => $this->integer()->unsigned()->null(),
            'date' => $this->date()->notNull(),
            'total_tasks' => $this->integer()->unsigned()->notNull()->defaultValue(0),
            'active_tasks' => $this->integer()->unsigned()->notNull()->defaultValue(0),
            'completed_tasks' => $this->integer()->unsigned()->notNull()->defaultValue(0),
        ]);
        $this->createIndex('uq-analytics_load-user_project_date', '{{%analytics_user_task_load}}', ['user_id', 'project_id', 'date'], true);
        $this->createIndex('idx-analytics_load-user', '{{%analytics_user_task_load}}', 'user_id');
    }

    public function safeDown(): void
    {
        $this->dropTable('{{%analytics_user_task_load}}');
    }
}
