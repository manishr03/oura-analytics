from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from oura_analytics.config import get_settings

_settings = get_settings()


engine = create_async_engine(
    url=_settings.database_url,
    echo=_settings.database_echo,
)

async_session_factory = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
)

async def get_session() -> AsyncIterator[AsyncSession]:
    """Yield one session per unit of work; commit and rollback are the caller's job."""
    async with async_session_factory() as session:
        yield session
