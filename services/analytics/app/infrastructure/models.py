from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, INTEGER
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def id_type() -> BIGINT:
    return BIGINT(unsigned=True).with_variant(Integer, "sqlite")


def core_id_type() -> INTEGER:
    return INTEGER(unsigned=True)


def unsigned_int_type() -> INTEGER:
    return INTEGER(unsigned=True).with_variant(Integer, "sqlite")


class ActionLog(Base):
    __tablename__ = "analytics_action_log"
    __table_args__ = (
        Index("idx-analytics_action_log-user_created", "user_id", "created_at"),
        Index("idx-analytics_action_log-project_created", "project_id", "created_at"),
        Index("idx-analytics_action_log-company_created", "company_id", "created_at"),
        Index("idx-analytics_action_log-action_type", "action_type"),
    )

    id: Mapped[int] = mapped_column(id_type(), primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[int] = mapped_column(core_id_type(), nullable=False)
    project_id: Mapped[int | None] = mapped_column(core_id_type())
    board_id: Mapped[int | None] = mapped_column(core_id_type())
    company_id: Mapped[int | None] = mapped_column(core_id_type())
    metadata_json: Mapped[dict[str, object] | None] = mapped_column("metadata", JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class TaskDwellTime(Base):
    __tablename__ = "analytics_task_dwell_time"
    __table_args__ = (
        Index("idx-analytics_dwell-task", "task_id"),
        Index("idx-analytics_dwell-column_entered", "column_id", "entered_at"),
        UniqueConstraint(
            "task_id", "column_id", "entered_at", name="uq-analytics_dwell-task_column_entered"
        ),
    )

    id: Mapped[int] = mapped_column(id_type(), primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(core_id_type(), nullable=False)
    column_id: Mapped[int] = mapped_column(core_id_type(), nullable=False)
    project_id: Mapped[int] = mapped_column(core_id_type(), nullable=False)
    board_id: Mapped[int] = mapped_column(core_id_type(), nullable=False)
    entered_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    left_at: Mapped[datetime | None] = mapped_column(DateTime)
    dwell_seconds: Mapped[int | None] = mapped_column(unsigned_int_type())
    user_id: Mapped[int | None] = mapped_column(BigInteger)


class UserTaskLoad(Base):
    __tablename__ = "analytics_user_task_load"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "project_id", "date", name="uq-analytics_load-user_project_date"
        ),
        Index("idx-analytics_load-user", "user_id"),
    )

    id: Mapped[int] = mapped_column(id_type(), primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    project_id: Mapped[int | None] = mapped_column(core_id_type())
    date: Mapped[date] = mapped_column(Date, nullable=False)
    total_tasks: Mapped[int] = mapped_column(unsigned_int_type(), nullable=False, default=0)
    active_tasks: Mapped[int] = mapped_column(unsigned_int_type(), nullable=False, default=0)
    completed_tasks: Mapped[int] = mapped_column(unsigned_int_type(), nullable=False, default=0)


class KtuRecord(Base):
    __tablename__ = "analytics_ktu_records"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "project_id",
            "period_start",
            "period_end",
            name="uq-analytics_ktu-user_project_period",
        ),
        Index("idx-analytics_ktu-project_start", "project_id", "period_start"),
    )

    id: Mapped[int] = mapped_column(id_type(), primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    project_id: Mapped[int] = mapped_column(core_id_type(), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    user_sp_sum: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total_sp_sum: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    ktu_value: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    calculated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AnalyticsSummary(Base):
    __tablename__ = "analytics_summary"
    __table_args__ = (
        UniqueConstraint(
            "scope_type",
            "scope_id",
            "metric_key",
            "period_start",
            "period_end",
            name="uq-analytics_summary-scope_metric_period",
        ),
    )

    id: Mapped[int] = mapped_column(id_type(), primary_key=True, autoincrement=True)
    scope_type: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_id: Mapped[int] = mapped_column(core_id_type(), nullable=False)
    metric_key: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_value: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    calculated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
