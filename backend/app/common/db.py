from flask import abort
from sqlalchemy.exc import IntegrityError

from app.extensions import db


def commit_or_409(message: str = "Conflicts with existing data.") -> None:
    """Commit; turn unique / FK-restrict violations into 409 Conflict."""
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409, message)
