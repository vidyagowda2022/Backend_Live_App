"""Passwords, tokens and role checks."""
import hashlib
import hmac
import os
import time

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    # Never store the real password. The random salt makes every hash different.
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + ":" + digest.hex()


def check_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    new = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(new.hex(), digest)


def make_token(user_id: int, role: str) -> str:
    payload = {"sub": str(user_id), "role": role, "exp": int(time.time()) + 86400}
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


def require(*roles: str):
    """Use as Depends(require("rider")). Returns {"id", "role"}."""
    def check(creds: HTTPAuthorizationCredentials | None = Depends(bearer)):
        token = creds.credentials if creds else ""
        try:
            data = jwt.decode(token, os.environ["JWT_SECRET"], algorithms=["HS256"])
        except jwt.PyJWTError:
            raise HTTPException(401, "Missing or invalid token")
        if data["role"] not in roles:
            raise HTTPException(403, "Your role cannot do this")
        return {"id": int(data["sub"]), "role": data["role"]}
    return check
