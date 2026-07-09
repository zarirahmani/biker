import os
from datetime import datetime

from sqlalchemy import JSON, DateTime, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

# Defaults to a local SQLite file so the project runs with zero setup.
# Point DATABASE_URL at Postgres (e.g. "postgresql+psycopg://user:pass@localhost/biker")
# once you're ready to move off SQLite.
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./biker.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


class RouteHistory(Base):
    __tablename__ = "route_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String, index=True)
    start: Mapped[list] = mapped_column(JSON)
    end: Mapped[list] = mapped_column(JSON)
    preference: Mapped[str] = mapped_column(String, default="fastest")
    distance_km: Mapped[float] = mapped_column()
    time_min: Mapped[float] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


def init_db() -> None:
    Base.metadata.create_all(engine)


def get_session() -> Session:
    return SessionLocal()
