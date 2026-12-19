"""为历史文档补组织归属与所有者 ACL。

只处理 organization_id 为空或缺少 DocumentAccessScope 的记录；
不会覆盖已经存在的 ACL 或跨组织文档。
"""

import argparse

from sqlalchemy import or_, select

from app.db.session import SessionLocal
from app.models.document import Document
from app.models.document_access import DocumentAccessScope
from app.models.identity import Membership, Organization, User


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--organization-slug", required=True)
    parser.add_argument("--owner-email", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    with SessionLocal() as db:
        org = db.scalar(
            select(Organization).where(
                Organization.slug == args.organization_slug.strip().lower()
            )
        )
        if org is None:
            parser.error("组织不存在")

        owner = db.scalar(
            select(User).where(
                User.email == args.owner_email.strip().lower()
            )
        )
        if owner is None:
            parser.error("所有者用户不存在")

        membership = db.get(Membership, (owner.id, org.id))
        if membership is None or not membership.is_active:
            parser.error("所有者不是该组织的有效成员")

        rows = db.execute(
            select(Document)
            .outerjoin(
                DocumentAccessScope,
                DocumentAccessScope.document_id
                == Document.document_id,
            )
            .where(
                or_(
                    Document.organization_id.is_(None),
                    DocumentAccessScope.document_id.is_(None),
                )
            )
            .order_by(Document.created_at.asc())
        ).scalars().all()

        updated = 0
        skipped = 0
        for document in rows:
            if (
                document.organization_id is not None
                and document.organization_id != org.id
            ):
                print(f"SKIP {document.document_id} 已属于其他组织")
                skipped += 1
                continue

            print(
                f"{'WOULD UPDATE' if args.dry_run else 'UPDATE'} "
                f"{document.document_id} {document.filename}"
            )
            if args.dry_run:
                updated += 1
                continue

            document.organization_id = org.id
            if db.get(DocumentAccessScope, document.document_id) is None:
                db.add(
                    DocumentAccessScope(
                        document_id=document.document_id,
                        organization_id=org.id,
                        owner_id=owner.id,
                    )
                )
            updated += 1

        if not args.dry_run:
            db.commit()

        print(
            f"updated={updated} skipped={skipped} "
            f"owner={owner.email} org={org.slug}"
        )


if __name__ == "__main__":
    main()
