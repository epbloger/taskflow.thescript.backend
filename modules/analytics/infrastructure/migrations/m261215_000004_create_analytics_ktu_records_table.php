<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\migrations;

use yii\db\Migration;

final class m261215_000004_create_analytics_ktu_records_table extends Migration
{
    public function safeUp(): void
    {
        $this->createTable('{{%analytics_ktu_records}}', [
            'id' => $this->bigPrimaryKey()->unsigned(),
            'user_id' => $this->bigInteger()->notNull(),
            'project_id' => $this->integer()->unsigned()->notNull(),
            'period_start' => $this->date()->notNull(),
            'period_end' => $this->date()->notNull(),
            'user_sp_sum' => $this->decimal(12, 2)->notNull(),
            'total_sp_sum' => $this->decimal(12, 2)->notNull(),
            'ktu_value' => $this->decimal(5, 2)->notNull(),
            'calculated_at' => $this->dateTime()->notNull(),
        ]);
        $this->createIndex('uq-analytics_ktu-user_project_period', '{{%analytics_ktu_records}}', ['user_id', 'project_id', 'period_start', 'period_end'], true);
        $this->createIndex('idx-analytics_ktu-project_start', '{{%analytics_ktu_records}}', ['project_id', 'period_start']);
    }

    public function safeDown(): void
    {
        $this->dropTable('{{%analytics_ktu_records}}');
    }
}
