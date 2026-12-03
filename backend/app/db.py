import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def database_url() -> str:
    return os.getenv("DATABASE_URL", "postgresql+psycopg://copilot:copilot_local@localhost:5432/copilot")


def session_factory(url: str):
    options = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    return sessionmaker(bind=create_engine(url, pool_pre_ping=True, **options), expire_on_commit=False)
