"""SQLAlchemy 엔진/세션."""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


engine = create_engine(
    settings.postgres_dsn,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    pool_timeout=5,        # 풀 획득 최대 대기 (기본 30s → 5s)
    pool_recycle=1800,     # 30분마다 연결 재활용 (좀비 연결 방지)
    future=True,
    # 서버 쪽 장기 유휴 트랜잭션 차단 — 라우트 최대 10초 쿼리, 30초 idle-in-txn 강제 종료
    connect_args={
        "options": "-c statement_timeout=10000 -c idle_in_transaction_session_timeout=30000",
    },
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_session() -> Iterator[Session]:
    """FastAPI Depends() 용 — 예외/클라이언트 disconnect 시에도 확실히 rollback + close."""
    session = SessionLocal()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        # 암묵적 트랜잭션이 남아있으면 rollback (idle in transaction 누수 방지)
        if session.in_transaction():
            session.rollback()
        session.close()
