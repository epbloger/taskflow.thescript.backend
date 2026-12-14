<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\listener;

use modules\analytics\infrastructure\persistence\AnalyticsEventRecorder as Recorder;
use modules\projects\domain\event\BoardCreatedEvent;
use modules\projects\domain\event\InvitationAcceptedEvent;
use modules\projects\domain\event\ProjectCreatedEvent;
use modules\projects\domain\event\ProjectMemberAddedEvent;
use modules\projects\domain\event\ProjectMemberRemovedEvent;

final class ProjectAnalyticsListener
{
    public function __construct(private Recorder $recorder)
    {
    }

    public function handle(object $event): void
    {
        $metadata = [];
        $projectId = null;
        $entityId = Recorder::id(Recorder::value($event, 'getAggregateId')) ?? 0;
        $userId = 0;
        $action = '';
        $entityType = 'project';
        $occurredAt = Recorder::date(Recorder::value($event, 'getOccurredAt'));

        if ($event instanceof ProjectCreatedEvent) {
            $action = 'project.created';
            $projectId = $entityId;
            $userId = $event->getOwnerId();
            $metadata = ['owner_id' => $userId, 'project_type' => $event->getType()];
        } elseif ($event instanceof ProjectMemberAddedEvent) {
            $action = 'project.member_added';
            $projectId = $entityId;
            $userId = $event->getAddedBy();
            $metadata = ['member_user_id' => $event->getUserId(), 'role' => $event->getRole()];
        } elseif ($event instanceof ProjectMemberRemovedEvent) {
            $action = 'project.member_removed';
            $projectId = $entityId;
            $userId = $event->getRemovedBy();
            $metadata = ['member_user_id' => $event->getUserId()];
        } elseif ($event instanceof BoardCreatedEvent) {
            $action = 'board.created';
            $entityType = 'board';
            $projectId = $event->getProjectId();
            $userId = $event->getCreatedBy();
            $metadata = ['project_id' => $projectId];
        } elseif ($event instanceof InvitationAcceptedEvent) {
            $action = 'project.invitation_accepted';
            $projectId = $event->getProjectId();
            $userId = $event->getUserId();
            $metadata = ['invitation_id' => $entityId, 'email' => $event->getEmail()];
            $entityId = $projectId;
        }

        if ($action === '') {
            return;
        }

        $this->recorder->record($action, $entityType, $entityId, $userId, $metadata, $projectId, null, null, $occurredAt);
    }
}
