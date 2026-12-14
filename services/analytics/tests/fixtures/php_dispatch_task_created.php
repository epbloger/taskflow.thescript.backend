<?php

declare(strict_types=1);

use core\application\port\IEventDispatcher;
use core\domain\valueObject\UserId;
use modules\tasks\domain\entity\Task;
use modules\tasks\domain\event\TaskCreatedEvent;
use modules\tasks\domain\valueObject\ColumnId;
use modules\tasks\domain\valueObject\PriorityId;
use modules\tasks\domain\valueObject\TaskId;
use modules\tasks\domain\valueObject\Title;

$root = dirname(__DIR__, 4);
require $root . '/vendor/autoload.php';
Dotenv\Dotenv::createImmutable($root)->safeLoad();

defined('YII_DEBUG') or define('YII_DEBUG', false);
defined('YII_ENV') or define('YII_ENV', 'prod');

require $root . '/vendor/yiisoft/yii2/Yii.php';

new yii\console\Application(require $root . '/config/console.php');
$task = new Task(
    new TaskId((int)getenv('ANALYTICS_E2E_TASK_ID')),
    new Title('Analytics E2E task'),
    new ColumnId((int)getenv('ANALYTICS_E2E_COLUMN_ID')),
    new PriorityId(1),
    new UserId((int)getenv('ANALYTICS_E2E_USER_ID')),
    (int)getenv('ANALYTICS_E2E_BOARD_ID'),
    assignedTo: new UserId((int)getenv('ANALYTICS_E2E_USER_ID')),
);

Yii::$container->get(IEventDispatcher::class)->dispatch(new TaskCreatedEvent($task));
fwrite(STDOUT, "PHP analytics task.created event dispatched\n");
