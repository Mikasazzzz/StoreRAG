# 让 Python 连接 PostgreSQL，管理数据库会话

# Engine：数据库连接的管理入口。
# Session：一次数据库操作过程使用的工作会话。
# Repository：把新增、查询、修改等 SQLAlchemy 操作封装成方法。

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from app.core.config import get_settings


settings = get_settings()

if not settings.DATABASE_URL:
    raise RuntimeError("DATABASE_URL 未配置")


# 1. 创建数据库 Engine
engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
)


# 2. 创建 Session 工厂
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


# 3. 提供 Session
def get_db():
    db: Session = SessionLocal()

    try:
        yield db
    finally:
        db.close()