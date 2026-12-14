<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\persistence;

use yii\db\ActiveRecord;

/**
 * @property int $user_id
 * @property string $action_type
 * @property string $entity_type
 * @property int $entity_id
 * @property int|null $project_id
 * @property int|null $board_id
 * @property int|null $company_id
 * @property string|array<string, mixed>|\yii\db\JsonExpression|null $metadata
 * @property string $created_at
 */
final class ActionLogAR extends ActiveRecord
{
    public static function tableName(): string
    {
        return '{{%analytics_action_log}}';
    }

    public function rules(): array
    {
        return [
            [['user_id', 'action_type', 'entity_type', 'entity_id', 'created_at'], 'required'],
            [['user_id'], 'integer'],
            [['entity_id', 'project_id', 'board_id', 'company_id'], 'integer'],
            [['metadata'], 'safe'],
            [['created_at'], 'safe'],
            [['action_type', 'entity_type'], 'string', 'max' => 64],
        ];
    }
}
