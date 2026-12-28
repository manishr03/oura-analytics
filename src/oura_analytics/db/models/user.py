from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base

class User(Base):
    __tablename__ = 'users'

    user_id: Mapped[str] = mapped_column(primary_key=True)
    user_email: Mapped[str] 
    access_token: Mapped[str] = mapped_column(nullable=False)
    expires_in: Mapped[int] = mapped_column(nullable=False)
    refresh_token: Mapped[str]



