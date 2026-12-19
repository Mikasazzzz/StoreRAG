from app.security.policies import (
    Action,
    DocumentResource,
    Principal,
    Role,
    is_allowed,
)


def make_user(
    user_id="u1",
    organization_id="org1",
    role=Role.VIEWER,
    is_active=True,
):
    return Principal(
        user_id=user_id,
        organization_id=organization_id,
        role=role,
        is_active=is_active,
    )


def make_document(
    owner_id="u2",
    organization_id="org1",
    readers=None,
):
    return DocumentResource(
        document_id="doc1",
        organization_id=organization_id,
        owner_id=owner_id,
        reader_ids=frozenset(readers or []),
    )


def test_private_document_denied_by_default():
    user = make_user()
    document = make_document()

    assert not is_allowed(
        user, Action.READ_DOCUMENT, document
    )


def test_shared_document_can_be_read():
    user = make_user()
    document = make_document(readers=["u1"])

    assert is_allowed(
        user, Action.READ_DOCUMENT, document
    )


def test_viewer_cannot_upload():
    assert not is_allowed(
        make_user(role=Role.VIEWER),
        Action.UPLOAD_DOCUMENT,
    )


def test_editor_can_delete_own_document():
    user = make_user(role=Role.EDITOR)
    document = make_document(owner_id="u1")

    assert is_allowed(
        user, Action.DELETE_DOCUMENT, document
    )


def test_editor_cannot_delete_other_document():
    user = make_user(role=Role.EDITOR)
    document = make_document(owner_id="u2")

    assert not is_allowed(
        user, Action.DELETE_DOCUMENT, document
    )


def test_admin_cannot_cross_organization():
    admin = make_user(role=Role.ADMIN)
    document = make_document(
        organization_id="org2"
    )

    assert not is_allowed(
        admin, Action.READ_DOCUMENT, document
    )


def test_disabled_user_has_no_permission():
    user = make_user(
        role=Role.ADMIN,
        is_active=False,
    )

    assert not is_allowed(
        user,
        Action.MANAGE_USERS,
    )