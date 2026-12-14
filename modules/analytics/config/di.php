<?php

declare(strict_types=1);

use modules\analytics\infrastructure\listener\CompanyAnalyticsListener;
use modules\analytics\infrastructure\listener\ProjectAnalyticsListener;
use modules\analytics\infrastructure\listener\TaskAnalyticsListener;
use modules\analytics\infrastructure\persistence\AnalyticsEventRecorder;
use modules\analytics\infrastructure\queue\RedisEventPublisher;

Yii::$container->setSingleton(RedisEventPublisher::class);
Yii::$container->setSingleton(AnalyticsEventRecorder::class);
Yii::$container->setSingleton(TaskAnalyticsListener::class);
Yii::$container->setSingleton(ProjectAnalyticsListener::class);
Yii::$container->setSingleton(CompanyAnalyticsListener::class);
