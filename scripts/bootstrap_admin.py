"""通过终端初始化首个组织管理员。"""

import argparse
import getpass
import re
from uuid import uuid4

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.identity import (
    Membership,
    Organization,
    User,
)
from app.security.auth import hash_password


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--org", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--email", required=True)

    args = parser.parse_args()

    slug = args.org.strip().lower()
    email = args.email.strip().lower()

    if not re.fullmatch(
        r"[a-z0-9][a-z0-9-]{1,63}", slug
    ):
        parser.error("组织标识格式无效")

    if "@" not in email:
        parser.error("邮箱格式无效")

    password = getpass.getpass(
        "设置管理员密码（至少 12 位）："
    )

    confirm = getpass.getpass("确认密码：")

    if (
        not 12 <= len(password) <= 128
        or password != confirm
    ):
        parser.error("密码长度不符合要求或两次密码不一致")

    with SessionLocal() as db:
        existing_org = db.scalar(
            select(Organization).where(
                Organization.slug == slug
            )
        )

        if existing_org is not None:
            parser.error("组织已经存在，不能重复初始化")

        existing_user = db.scalar(
            select(User).where(User.email == email)
        )

        if existing_user is not None:
            parser.error("邮箱已经存在")

        org = Organization(
            id=uuid4().hex,
            slug=slug,
            name=args.name.strip(),
        )

        user = User(
            id=uuid4().hex,
            email=email,
            password_hash=hash_password(password),
        )

        membership = Membership(
            user_id=user.id,
            organization_id=org.id,
            role="admin",
        )

        db.add_all([org, user, membership])
        db.commit()

        print(f"初始化成功：{slug} / {email}")


if __name__ == "__main__":
    main()