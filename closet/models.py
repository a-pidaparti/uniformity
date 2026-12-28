from datetime import datetime, timezone

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from closet.storage import new_id


def now():
    return datetime.now(timezone.utc).isoformat()


class Base(DeclarativeBase):
    pass


class Item(Base):
    __tablename__ = "item"
    __table_args__ = (
        CheckConstraint("category IN ('shirt', 'pants', 'shoes', 'watch')"),
        CheckConstraint("dirty_count BETWEEN 0 AND quantity"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str]
    category: Mapped[str]
    subtype: Mapped[str] = mapped_column(default="")
    brand: Mapped[str] = mapped_column(default="")
    size: Mapped[str] = mapped_column(String(80), default="")
    color: Mapped[str] = mapped_column(default="")
    tags: Mapped[str] = mapped_column(default="")
    notes: Mapped[str] = mapped_column(default="")
    quantity: Mapped[int] = mapped_column(default=1)
    work: Mapped[bool] = mapped_column(default=False)
    bar: Mapped[bool] = mapped_column(default=False)
    lounge: Mapped[bool] = mapped_column(default=False)
    gym: Mapped[bool] = mapped_column(default=False)
    other: Mapped[bool] = mapped_column(default=False)
    dirty_count: Mapped[int] = mapped_column(default=0)
    last_dirty_at: Mapped[str | None]
    archived_at: Mapped[str | None]
    photo_id: Mapped[str | None] = mapped_column(String(32))
    revision: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[str] = mapped_column(default=now)

    @property
    def clean_count(self):
        return self.quantity - self.dirty_count

    def mark_copy(self, *, dirty: bool):
        if dirty:
            if not self.clean_count:
                return
            self.dirty_count += 1
            self.last_dirty_at = now()
        else:
            if not self.dirty_count:
                return
            self.dirty_count -= 1
        self.revision += 1

    @property
    def availability(self):
        if self.archived_at:
            return "Archived"
        return "Clean" if self.clean_count else "Dirty"


class Draft(Base):
    __tablename__ = "draft"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    filename: Mapped[str]
    original_type: Mapped[str]
    width: Mapped[int]
    height: Mapped[int]
    quantity: Mapped[int] = mapped_column(default=1)
    suggestions: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(default=now)


class Photo(Base):
    __tablename__ = "photo"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("item.id"), index=True)
    source_id: Mapped[str | None] = mapped_column(ForeignKey("photo.id"))
    original_type: Mapped[str | None]
    width: Mapped[int]
    height: Mapped[int]
    created_at: Mapped[str] = mapped_column(default=now)


class Outfit(Base):
    __tablename__ = "outfit"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str]
    notes: Mapped[str] = mapped_column(default="")
    revision: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[str] = mapped_column(default=now)


class OutfitItem(Base):
    __tablename__ = "outfit_item"
    __table_args__ = (
        UniqueConstraint("outfit_id", "item_id"),
        CheckConstraint("slot IN ('shirt', 'pants', 'shoes', 'watch', 'layer')"),
    )

    outfit_id: Mapped[str] = mapped_column(ForeignKey("outfit.id", ondelete="CASCADE"), primary_key=True)
    slot: Mapped[str] = mapped_column(primary_key=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("item.id"), index=True)
