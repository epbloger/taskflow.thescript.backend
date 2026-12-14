<?php

declare(strict_types=1);

namespace modules\analytics\infrastructure\listener;

use modules\analytics\infrastructure\persistence\AnalyticsEventRecorder as Recorder;
use modules\company\domain\event\CompanyCreatedEvent;
use modules\company\domain\event\CompanyInvitationAcceptedEvent;
use modules\company\domain\event\CompanyMemberAddedEvent;
use modules\company\domain\event\CompanyMemberRemovedEvent;

final class CompanyAnalyticsListener
{
    public function __construct(private Recorder $recorder)
    {
    }

    public function handle(object $event): void
    {
        $companyId = Recorder::id(Recorder::value($event, 'getAggregateId')) ?? 0;
        $occurredAt = Recorder::date(Recorder::value($event, 'getOccurredAt'));

        if ($event instanceof CompanyCreatedEvent) {
            $this->recorder->record(
                'company.created',
                'company',
                $companyId,
                $event->getOwnerId(),
                ['owner_id' => $event->getOwnerId(), 'company_name' => $event->getCompanyName()],
                null,
                null,
                $companyId,
                $occurredAt,
            );
            return;
        }

        if ($event instanceof CompanyMemberAddedEvent) {
            $this->recorder->record(
                'company.member_added',
                'company',
                $companyId,
                $event->getUserId(),
                ['user_id' => $event->getUserId(), 'role' => $event->getRole()],
                null,
                null,
                $companyId,
                $occurredAt,
            );
            return;
        }

        if ($event instanceof CompanyMemberRemovedEvent) {
            $this->recorder->record(
                'company.member_removed',
                'company',
                $companyId,
                $event->getUserId(),
                ['user_id' => $event->getUserId()],
                null,
                null,
                $companyId,
                $occurredAt,
            );
            return;
        }

        if ($event instanceof CompanyInvitationAcceptedEvent) {
            $this->recorder->record(
                'company.invitation_accepted',
                'company',
                $companyId,
                $event->getUserId(),
                ['user_id' => $event->getUserId(), 'email' => $event->getEmail()],
                null,
                null,
                $companyId,
                $occurredAt,
            );
        }
    }
}
