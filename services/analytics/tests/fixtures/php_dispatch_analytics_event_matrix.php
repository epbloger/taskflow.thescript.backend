<?php

declare(strict_types=1);

use core\application\port\IEventDispatcher;
use core\domain\valueObject\UserId;
use modules\company\domain\entity\Company;
use modules\company\domain\event\CompanyCreatedEvent;
use modules\company\domain\event\CompanyInvitationAcceptedEvent;
use modules\company\domain\event\CompanyMemberAddedEvent;
use modules\company\domain\event\CompanyMemberRemovedEvent;
use modules\company\domain\valueObject\CompanyId;
use modules\projects\domain\entity\Board;
use modules\projects\domain\entity\Invitation;
use modules\projects\domain\entity\Project;
use modules\projects\domain\entity\ProjectUser;
use modules\projects\domain\event\BoardCreatedEvent;
use modules\projects\domain\event\InvitationAcceptedEvent;
use modules\projects\domain\event\ProjectCreatedEvent;
use modules\projects\domain\event\ProjectMemberAddedEvent;
use modules\projects\domain\event\ProjectMemberRemovedEvent;
use modules\projects\domain\valueObject\BoardId;
use modules\projects\domain\valueObject\InvitationStatus;
use modules\projects\domain\valueObject\ProjectId;
use modules\projects\domain\valueObject\ProjectType;
use modules\projects\domain\valueObject\UserRole;
use modules\tasks\domain\entity\Comment;
use modules\tasks\domain\entity\Task;
use modules\tasks\domain\entity\TimeInterval;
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
use modules\tasks\domain\valueObject\ColumnId;
use modules\tasks\domain\valueObject\CommentId;
use modules\tasks\domain\valueObject\Duration;
use modules\tasks\domain\valueObject\PriorityId;
use modules\tasks\domain\valueObject\StickerId;
use modules\tasks\domain\valueObject\TaskId;
use modules\tasks\domain\valueObject\TimeIntervalId;
use modules\tasks\domain\valueObject\Title;

$root = dirname(__DIR__, 4);
require $root . '/vendor/autoload.php';
Dotenv\Dotenv::createImmutable($root)->safeLoad();

defined('YII_DEBUG') or define('YII_DEBUG', false);
defined('YII_ENV') or define('YII_ENV', 'prod');

require $root . '/vendor/yiisoft/yii2/Yii.php';
new yii\console\Application(require $root . '/config/console.php');

$taskId = (int)getenv('ANALYTICS_E2E_TASK_ID');
$userId = (int)getenv('ANALYTICS_E2E_USER_ID');
$otherUserId = (int)getenv('ANALYTICS_E2E_OTHER_USER_ID');
$projectId = (int)getenv('ANALYTICS_E2E_PROJECT_ID');
$boardId = (int)getenv('ANALYTICS_E2E_BOARD_ID');
$readyColumnId = (int)getenv('ANALYTICS_E2E_COLUMN_ID');
$doneColumnId = (int)getenv('ANALYTICS_E2E_DONE_COLUMN_ID');
$companyId = (int)getenv('ANALYTICS_E2E_COMPANY_ID');
$commentId = (int)getenv('ANALYTICS_E2E_COMMENT_ID');
$invitationId = (int)getenv('ANALYTICS_E2E_INVITATION_ID');
$intervalBaseId = (int)getenv('ANALYTICS_E2E_INTERVAL_BASE_ID');

$task = new Task(
    new TaskId($taskId),
    new Title('Analytics event matrix task'),
    new ColumnId($readyColumnId),
    new PriorityId(1),
    new UserId($userId),
    $boardId,
    assignedTo: new UserId($userId),
);
$movedTask = new Task(
    new TaskId($taskId),
    new Title('Analytics event matrix task'),
    new ColumnId($doneColumnId),
    new PriorityId(1),
    new UserId($userId),
    $boardId,
    assignedTo: new UserId($otherUserId),
);
$project = new Project(
    new ProjectId($projectId),
    'Analytics event matrix project',
    new ProjectType(ProjectType::COLLABORATIVE),
    new UserId($userId),
);
$projectUser = new ProjectUser(
    new ProjectId($projectId),
    new UserId($otherUserId),
    new UserRole(UserRole::MEMBER),
);
$board = new Board(
    new BoardId($boardId),
    new ProjectId($projectId),
    'Analytics event matrix board',
    new UserId($userId),
);
$now = new DateTimeImmutable();
$invitation = new Invitation(
    $invitationId,
    new ProjectId($projectId),
    'analytics-matrix@example.test',
    new UserId($userId),
    'analytics-matrix-token',
    new InvitationStatus(InvitationStatus::PENDING),
    $now,
    $now->modify('+1 day'),
);
$company = new Company(
    new CompanyId($companyId),
    'Analytics event matrix company',
    new UserId($userId),
);
$comment = new Comment(
    new CommentId($commentId),
    new TaskId($taskId),
    new UserId($userId),
    'Analytics event matrix comment',
);
$start = $now->modify('-120 seconds');
$stoppedInterval = new TimeInterval(
    new TimeIntervalId($intervalBaseId + 1),
    new TaskId($taskId),
    new UserId($userId),
    $start,
    type: TimeInterval::TYPE_TIMER,
);
$stoppedInterval->stop($now, 'Analytics event matrix interval');
$loggedInterval = new TimeInterval(
    new TimeIntervalId($intervalBaseId + 2),
    new TaskId($taskId),
    new UserId($userId),
    $start,
    $now,
    new Duration(120),
    'Analytics event matrix manual interval',
    TimeInterval::TYPE_PLAN,
);

$events = [
    new TaskCreatedEvent($task),
    new TaskMovedToColumnEvent($movedTask, new ColumnId($readyColumnId), $userId),
    new TaskAssignedEvent($movedTask, new UserId($userId), $userId),
    new TaskUpdatedEvent($task, ['title' => 'Analytics event matrix task'], $userId),
    new TaskSoftDeletedEvent($task, $userId),
    new TaskRestoredEvent($task, $userId),
    new CommentAddedEvent($comment),
    new CommentUpdatedEvent($comment),
    new StickerAttachedToTaskEvent(new TaskId($taskId), new StickerId((int)getenv('ANALYTICS_E2E_STICKER_ID')), $userId),
    new TimerStartedEvent(new TimeInterval(
        new TimeIntervalId($intervalBaseId),
        new TaskId($taskId),
        new UserId($userId),
        $start,
        type: TimeInterval::TYPE_TIMER,
    )),
    new TimerStoppedEvent($stoppedInterval),
    new IntervalLoggedEvent($loggedInterval),
    new ProjectCreatedEvent($project),
    new ProjectMemberAddedEvent($projectUser, $userId),
    new ProjectMemberRemovedEvent(new ProjectId($projectId), new UserId($otherUserId), $userId),
    new BoardCreatedEvent($board),
    new InvitationAcceptedEvent($invitation, new UserId($otherUserId)),
    new CompanyCreatedEvent($company),
    new CompanyMemberAddedEvent($companyId, $otherUserId, UserRole::MEMBER),
    new CompanyMemberRemovedEvent($companyId, $otherUserId),
    new CompanyInvitationAcceptedEvent($companyId, 'analytics-matrix@example.test', $otherUserId),
];

$dispatcher = Yii::$container->get(IEventDispatcher::class);
foreach ($events as $event) {
    $dispatcher->dispatch($event);
}

fwrite(STDOUT, count($events) . " analytics events dispatched\n");
