from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from .db import Base


class UTCDateTime(TypeDecorator):

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime not allowed, use timezone-aware UTC")
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc)


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("status IN ('pass', 'fail')", name="ck_runs_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=lambda: datetime.now(timezone.utc)
    )
    # inputs
    bits: Mapped[int]
    fs_mhz: Mapped[float]
    fin_mhz: Mapped[float]
    amp_dbfs: Mapped[float]
    noise_lsb: Mapped[float]
    hd2_dbc: Mapped[float]
    hd3_dbc: Mapped[float]
    seed: Mapped[int]
    min_enob: Mapped[float]
    # results
    snr_db: Mapped[float]
    sinad_db: Mapped[float]
    sfdr_dbc: Mapped[float]
    thd_db: Mapped[float]
    enob: Mapped[float]
    status: Mapped[str] = mapped_column(String(8))
