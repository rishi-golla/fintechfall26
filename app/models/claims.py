"""Initial intake contract; extend through reviewed migrations as contracts settle."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Claim(Base):
    __tablename__ = "claim"
    __table_args__ = {"schema": "core"}
    id: Mapped[str] = mapped_column(String, primary_key=True)
    payer_id: Mapped[str] = mapped_column(String, index=True)
    patient_id: Mapped[str] = mapped_column(String)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String, index=True)
    payload: Mapped[dict] = mapped_column(JSONB)


class ClaimLine(Base):
    __tablename__ = "claim_line"
    __table_args__ = {"schema": "core"}
    id: Mapped[str] = mapped_column(String, primary_key=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("core.claim.id"), index=True)
    cpt: Mapped[str] = mapped_column(String, index=True)
    charge: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    paid: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    carc: Mapped[str | None] = mapped_column(String, nullable=True, index=True)


class IntakeEvent(Base):
    __tablename__ = "intake_event"
    __table_args__ = (UniqueConstraint("content_hash"), {"schema": "ops"})
    id: Mapped[str] = mapped_column(String, primary_key=True)
    content_hash: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSONB)
    published: Mapped[bool] = mapped_column(Boolean, default=False)


class Case(Base):
    __tablename__ = "case"
    __table_args__ = {"schema": "ops"}
    id: Mapped[str] = mapped_column(String, primary_key=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("core.claim.id"), unique=True)
    status: Mapped[str] = mapped_column(String, default="queued", index=True)
    priority: Mapped[int] = mapped_column(Integer, default=1)
    score: Mapped[int] = mapped_column(Integer, default=0)
    dollars_at_risk: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())


class ScreenResult(Base):
    __tablename__ = "screen_result"
    __table_args__ = {"schema": "ops"}
    claim_id: Mapped[str] = mapped_column(ForeignKey("core.claim.id"), primary_key=True)
    version: Mapped[str] = mapped_column(String)
    findings: Mapped[list] = mapped_column(JSONB)


class RoutingOutbox(Base):
    __tablename__ = "routing_outbox"
    __table_args__ = {"schema": "ops"}
    id: Mapped[str] = mapped_column(String, primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("ops.case.id"), unique=True)
    delivered: Mapped[bool] = mapped_column(Boolean, default=False)
    task_id: Mapped[str | None] = mapped_column(String, nullable=True)
    transport: Mapped[str | None] = mapped_column(String, nullable=True)

    attempts: Mapped[int] = mapped_column(Integer, default=0)
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String, nullable=True)
    polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    task_state: Mapped[str | None] = mapped_column(String, nullable=True)
    task_snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)


class Document(Base):
    __tablename__ = "document"
    __table_args__ = {"schema": "core"}
    id: Mapped[str] = mapped_column(String, primary_key=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("core.claim.id"), index=True)
    kind: Mapped[str] = mapped_column(String)
    text: Mapped[str] = mapped_column(String)
    content_hash: Mapped[str] = mapped_column(String)
    page_map: Mapped[list] = mapped_column(JSONB)
