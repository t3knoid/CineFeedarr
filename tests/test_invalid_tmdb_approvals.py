"""Issue #23: invalid approval IDs must fail closed, with no movie creation.

TMDB 404 handling is not covered until approved-ID API validation is added.
"""
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from cinefeedarr.db import Base
from cinefeedarr.match_approvals import MatchApproval, approve
from cinefeedarr.models import Movie


@pytest.fixture
def db():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()

@pytest.mark.parametrize('invalid_id', [None, 0, -1, True, False, '123', 1.5])
def test_invalid_id_is_rejected_without_persisting(db, invalid_id):
    with pytest.raises(ValueError):
        approve(db, source='iffr', external_id='film-1',
                tmdb_id=invalid_id, approved_by='reviewer')
    db.rollback()
    assert db.scalar(select(MatchApproval)) is None
    assert db.scalar(select(Movie)) is None

def test_invalid_update_does_not_replace_existing_approval(db):
    approve(db, source='iffr', external_id='film-1', tmdb_id=123,
            approved_by='reviewer')
    db.commit()
    with pytest.raises(ValueError):
        approve(db, source='iffr', external_id='film-1', tmdb_id=-99,
                approved_by='reviewer')
    db.rollback()
    assert db.scalar(select(MatchApproval)).tmdb_id == 123
