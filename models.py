"""SQLite models for accounts, practice attempts, and their reports."""

from datetime import UTC, datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


db = SQLAlchemy(model_class=Base)


class User(db.Model):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(db.String(32), unique=True)
    password_hash: Mapped[str] = mapped_column(db.Text)


class PracticeSession(db.Model):
    __tablename__ = "sessions"
    __table_args__ = (db.Index("ix_sessions_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(db.ForeignKey("users.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(db.String(24))
    prompt: Mapped[str] = mapped_column(db.Text)
    transcript: Mapped[str] = mapped_column(db.Text)
    duration: Mapped[float]
    # SQLite drops timezone information. Store naive UTC and restore it on output.
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC).replace(tzinfo=None)
    )
    report: Mapped["Report"] = relationship(cascade="all, delete-orphan")


class Report(db.Model):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(
        db.ForeignKey("sessions.id", ondelete="CASCADE"), unique=True
    )
    wpm: Mapped[float]
    filler_count: Mapped[int]
    vocab_richness: Mapped[float]
    readability: Mapped[float]
    sentiment: Mapped[str] = mapped_column(db.String(8))
    score: Mapped[int]
    tips_json: Mapped[list] = mapped_column(db.JSON)
    # Keep the remaining metrics verbatim so old reports survive scoring updates.
    details: Mapped[dict] = mapped_column(db.JSON)

    def as_dict(self):
        return {
            **self.details,
            "wpm": self.wpm,
            "filler_count": self.filler_count,
            "vocab_richness": self.vocab_richness,
            "readability": self.readability,
            "sentiment": self.sentiment,
            "score": self.score,
            "tips": self.tips_json,
        }
