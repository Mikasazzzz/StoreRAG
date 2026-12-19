"""聊天历史持久化与用户隔离测试。"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.identity import Membership, Organization, User
from app.services.chat_history_service import ChatHistoryService


def make_db():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine


def seed(db: Session):
    db.add_all([
        Organization(id="o" * 32, slug="demo", name="Demo"),
        User(
            id="u" * 32,
            email="u@example.com",
            password_hash="x",
        ),
        User(
            id="v" * 32,
            email="v@example.com",
            password_hash="x",
        ),
        Membership(
            user_id="u" * 32,
            organization_id="o" * 32,
            role="viewer",
        ),
        Membership(
            user_id="v" * 32,
            organization_id="o" * 32,
            role="viewer",
        ),
    ])
    db.commit()


def test_turns_are_persisted_and_scoped_to_user():
    engine = make_db()
    with Session(engine) as db:
        seed(db)
        service = ChatHistoryService(db)
        service.save_turn(
            user_id="u" * 32,
            organization_id="o" * 32,
            conversation_id="c1",
            question="晚班交接要确认什么？",
            answer="现金、设备、效期和待办。",
            sources=[{"document_id": "doc1"}],
            metadata={"intent": "knowledge_query"},
        )
        service.save_turn(
            user_id="u" * 32,
            organization_id="o" * 32,
            conversation_id="c1",
            question="再说一次",
            answer="同上。",
            sources=[],
            metadata={"intent": "knowledge_query"},
        )

        rows = service.list_sessions(
            user_id="u" * 32,
            organization_id="o" * 32,
        )
        assert len(rows) == 1
        assert len(rows[0]["messages"]) == 4
        assert rows[0]["messages"][0]["role"] == "user"

        assert service.get_session(
            user_id="v" * 32,
            organization_id="o" * 32,
            conversation_id="c1",
        ) is None
        assert service.delete_session(
            user_id="v" * 32,
            organization_id="o" * 32,
            conversation_id="c1",
        ) is False

        assert service.delete_session(
            user_id="u" * 32,
            organization_id="o" * 32,
            conversation_id="c1",
        ) is True
        assert service.list_sessions(
            user_id="u" * 32,
            organization_id="o" * 32,
        ) == []
    engine.dispose()
