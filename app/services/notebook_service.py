import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.notebook import Notebook
from app.schemas.notebook import NotebookCreate, NotebookUpdate


def create_notebook(db: Session, user: User, payload: NotebookCreate) -> Notebook:
    notebook = Notebook(user_id=user.id, title=payload.title)
    db.add(notebook)
    db.commit()
    db.refresh(notebook)
    return notebook


def list_notebooks(db: Session, user: User) -> list[Notebook]:
    stmt = (
        select(Notebook)
        .where(Notebook.user_id == user.id)
        .order_by(Notebook.updated_at.desc())
    )
    return list(db.scalars(stmt).all())


def get_notebook(db: Session, user: User, notebook_id: uuid.UUID) -> Notebook:
    notebook = db.get(Notebook, notebook_id)
    if notebook is None or notebook.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notebook not found"
        )
    return notebook


def update_notebook(
    db: Session, user: User, notebook_id: uuid.UUID, payload: NotebookUpdate
) -> Notebook:
    notebook = get_notebook(db, user, notebook_id)
    notebook.title = payload.title
    db.commit()
    db.refresh(notebook)
    return notebook


def delete_notebook(db: Session, user: User, notebook_id: uuid.UUID) -> None:
    notebook = get_notebook(db, user, notebook_id)
    db.delete(notebook)
    db.commit()
