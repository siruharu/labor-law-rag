from __future__ import annotations

from abc import ABC, abstractmethod

from sqlalchemy.orm import Session

from labor_ai.db.models import Base


class Repository[ModelT: Base](ABC):
    """Narrow persistence boundary; search SQL belongs in retrieve/."""

    def __init__(self, session: Session) -> None:
        self.session = session

    @abstractmethod
    def add(self, entity: ModelT) -> ModelT:
        """Persist an entity in the current unit of work."""

    @abstractmethod
    def get(self, entity_id: int) -> ModelT | None:
        """Load an entity by primary key."""


class SqlAlchemyRepository[ModelT: Base](Repository[ModelT]):
    def __init__(self, session: Session, model: type[ModelT]) -> None:
        super().__init__(session)
        self.model = model

    def add(self, entity: ModelT) -> ModelT:
        self.session.add(entity)
        return entity

    def get(self, entity_id: int) -> ModelT | None:
        return self.session.get(self.model, entity_id)

