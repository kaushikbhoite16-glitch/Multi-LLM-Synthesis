from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from app.config import get_database_connect_args, settings
import os

class Base(DeclarativeBase):
    pass

_raw_db_url = os.getenv("DATABASE_URL") or settings.DATABASE_URL
_is_sqlite = "sqlite" in settings.DATABASE_URL

_engine_kwargs = {
    "echo": False,
    "connect_args": get_database_connect_args(_raw_db_url),
}
if not _is_sqlite:
    _engine_kwargs.update({
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "pool_size": 5,
        "max_overflow": 10,
    })

engine = create_async_engine(settings.DATABASE_URL, **_engine_kwargs)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)

async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
