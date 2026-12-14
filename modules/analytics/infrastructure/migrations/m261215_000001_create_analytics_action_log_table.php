<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\migrations;

use yii\db\Migration;

final class m261215_000001_create_analytics_action_log_table extends Migration
{
    public function safeUp(): void
    {
        $this->createTable('{{%analytics_action_log}}', [
            'id' => $this->bigPrimaryKey()->unsigned(),
            'user_id' => $this->bigInteger()->notNull(),
            'action_type' => $this->string(64)->notNull(),
            'entity_type' => $this->string(64)->notNull(),
            'entity_id' => $this->integer()->unsigned()->notNull(),
            'project_id' => $this->integer()->unsigned()->null(),
            'board_id' => $this->integer()->unsigned()->null(),
            'company_id' => $this->integer()->unsigned()->null(),
            'metadata' => $this->json()->null(),
            'created_at' => $this->dateTime()->notNull(),
        ]);
        $this->createIndex('idx-analytics_action_log-user_created', '{{%analytics_action_log}}', ['user_id', 'created_at']);
        $this->createIndex('idx-analytics_action_log-project_created', '{{%analytics_action_log}}', ['project_id', 'created_at']);
        $this->createIndex('idx-analytics_action_log-company_created', '{{%analytics_action_log}}', ['company_id', 'created_at']);
        $this->createIndex('idx-analytics_action_log-action_type', '{{%analytics_action_log}}', 'action_type');
    }

    public function safeDown(): void
    {
        $this->dropTable('{{%analytics_action_log}}');
    }
}
