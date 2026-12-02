from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import BaseModel


class WorkspaceState(BaseModel):
    """Durable user drafts/preferences and the business-wide held-bill shelf."""
    __tablename__ = "workspace_state"
    __table_args__ = (UniqueConstraint("business_id", "scope", "key", name="uq_workspace_scope_key"),)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    scope: Mapped[str] = mapped_column(String(36))
    key: Mapped[str] = mapped_column(String(24))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[str] = mapped_column(Text)
