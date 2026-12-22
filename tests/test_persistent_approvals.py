"""SQLite approval persistence, isolation, update and revocation."""
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from cinefeedarr.db import Base
from cinefeedarr.match_approvals import MatchApproval, approve, revoke

@pytest.fixture
def factory(tmp_path):
    engine=create_engine(f'sqlite+pysqlite:///{tmp_path / "approvals.db"}')
    Base.metadata.create_all(engine)
    yield lambda: Session(engine)
    engine.dispose()

def test_approval_survives_new_session(factory):
    with factory() as s:
        approve(s,source='iffr',external_id='film-1',tmdb_id=123,approved_by='reviewer')
        s.commit()
    with factory() as s:
        item=s.scalar(select(MatchApproval))
        assert (item.source,item.external_id,item.tmdb_id,item.approved_by)==('iffr','film-1',123,'reviewer')

def test_approvals_are_source_scoped_and_upserted(factory):
    with factory() as s:
        approve(s,source='iffr',external_id='same',tmdb_id=123,approved_by='reviewer')
        approve(s,source='letterboxd',external_id='same',tmdb_id=456,approved_by='reviewer')
        approve(s,source='iffr',external_id='same',tmdb_id=789,approved_by='reviewer2')
        s.commit()
    with factory() as s:
        rows={(a.source,a.external_id):a.tmdb_id for a in s.scalars(select(MatchApproval))}
        assert rows=={('iffr','same'):789,('letterboxd','same'):456}

def test_revocation_persists(factory):
    with factory() as s:
        approve(s,source='iffr',external_id='film-1',tmdb_id=123,approved_by='reviewer')
        s.commit()
        assert revoke(s,source='iffr',external_id='film-1')
        s.commit()
    with factory() as s:
        assert s.scalar(select(MatchApproval)) is None

def test_invalid_approval_rejected(factory):
    with factory() as s:
        with pytest.raises(ValueError):
            approve(s,source='iffr',external_id='film-1',tmdb_id=0,approved_by='reviewer')
