from sqlalchemy import Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import BaseModel


class DesktopSettings(BaseModel):
    __tablename__ = "desktop_settings"
    payload: Mapped[str] = mapped_column(Text)
