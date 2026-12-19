"""密码哈希与 JWT Token 的签发、校验。"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash

from app.core.config import get_settings


_password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """把明文密码转换成安全哈希。"""
    return _password_hash.hash(password)


def verify_password(
    password: str,
    stored_hash: str,
) -> bool:
    """验证用户输入的密码。"""
    try:
        return _password_hash.verify(
            password, stored_hash
        )
    except (ValueError, TypeError):
        return False


def _secret(cfg) -> str:
    secret = cfg.JWT_SECRET_KEY

    if len(secret.encode("utf-8")) < 32:
        raise RuntimeError(
            "JWT_SECRET_KEY 必须配置为至少 32 字节的随机密钥"
        )

    return secret


def create_access_token(
    *,
    user_id: str,
    organization_id: str,
    auth_version: int,
    settings=None,
) -> str:
    """为已经验证身份的用户签发 JWT。"""

    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)

    claims = {
        "sub": user_id,
        "org_id": organization_id,
        "ver": auth_version,
        "typ": "access",
        "jti": uuid4().hex,
        "iss": cfg.JWT_ISSUER,
        "aud": cfg.JWT_AUDIENCE,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(
            minutes=cfg.JWT_ACCESS_MINUTES
        ),
    }

    return jwt.encode(
        claims,
        _secret(cfg),
        algorithm="HS256",
    )


def decode_access_token(
    token: str,
    *,
    settings=None,
) -> dict:
    """验证签名、有效期、签发方和接收方。"""

    cfg = settings or get_settings()

    claims = jwt.decode(
        token,
        _secret(cfg),
        algorithms=["HS256"],
        issuer=cfg.JWT_ISSUER,
        audience=cfg.JWT_AUDIENCE,
        options={
            "require": [
                "sub",
                "org_id",
                "ver",
                "typ",
                "jti",
                "iss",
                "aud",
                "iat",
                "nbf",
                "exp",
            ],
        },
    )

    if (
        claims.get("typ") != "access"
        or not isinstance(claims.get("sub"), str)
        or not isinstance(claims.get("org_id"), str)
        or type(claims.get("ver")) is not int
    ):
        raise InvalidTokenError(
            "JWT claims 不合法"
        )

    return claims