<?php

declare(strict_types=1);

namespace modules\analytics;

use core\application\port\IEventDispatcher;
use modules\analytics\infrastructure\listener\CompanyAnalyticsListener;
use modules\analytics\infrastructure\listener\ProjectAnalyticsListener;
use modules\analytics\infrastructure\listener\TaskAnalyticsListener;
use modules\company\domain\event\CompanyCreatedEvent;
use modules\company\domain\event\CompanyInvitationAcceptedEvent;
use modules\company\domain\event\CompanyMemberAddedEvent;
use modules\company\domain\event\CompanyMemberRemovedEvent;
use modules\projects\domain\event\BoardCreatedEvent;
use modules\projects\domain\event\InvitationAcceptedEvent;
use modules\projects\domain\event\ProjectCreatedEvent;
use modules\projects\domain\event\ProjectMemberAddedEvent;
use modules\projects\domain\event\ProjectMemberRemovedEvent;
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
use yii\base\BootstrapInterface;
use yii\base\Module as BaseModule;

final class Module extends BaseModule implements BootstrapInterface
{
    public function bootstrap($app): void
    {
        $dispatcher = \Yii::$container->get(IEventDispatcher::class);
        $taskListener = \Yii::$container->get(TaskAnalyticsListener::class);
        $projectListener = \Yii::$container->get(ProjectAnalyticsListener::class);
        $companyListener = \Yii::$container->get(CompanyAnalyticsListener::class);

        foreach ([
            TaskCreatedEvent::class,
            TaskMovedToColumnEvent::class,
            TaskAssignedEvent::class,
            TaskUpdatedEvent::class,
            TaskSoftDeletedEvent::class,
            TaskRestoredEvent::class,
            CommentAddedEvent::class,
            CommentUpdatedEvent::class,
            StickerAttachedToTaskEvent::class,
            TimerStartedEvent::class,
            TimerStoppedEvent::class,
            IntervalLoggedEvent::class,
        ] as $eventClass) {
            $dispatcher->addListener($eventClass, [$taskListener, 'handle']);
        }

        foreach ([
            ProjectCreatedEvent::class,
            ProjectMemberAddedEvent::class,
            ProjectMemberRemovedEvent::class,
            BoardCreatedEvent::class,
            InvitationAcceptedEvent::class,
        ] as $eventClass) {
            $dispatcher->addListener($eventClass, [$projectListener, 'handle']);
        }

        foreach ([
            CompanyCreatedEvent::class,
            CompanyMemberAddedEvent::class,
            CompanyMemberRemovedEvent::class,
            CompanyInvitationAcceptedEvent::class,
        ] as $eventClass) {
            $dispatcher->addListener($eventClass, [$companyListener, 'handle']);
        }
    }
}
