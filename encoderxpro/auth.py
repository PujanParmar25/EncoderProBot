"""
Strict Owner-Only Authentication & Authorization
"""

from .config import OWNER_ID
from .database import db


def is_owner(user_id: int | None) -> bool:
    if not OWNER_ID or not user_id:
        return False
    return int(user_id) == int(OWNER_ID)


def is_sudo(user_id: int | None) -> bool:
    if is_owner(user_id):
        return True
    if not user_id:
        return False
    return db.get_auth_user_role(int(user_id)) == "sudo"


def is_authorized(user_id: int | None) -> bool:
    """
    Only OWNER_ID is authorized by default.
    Explicitly added sudo/auth users are permitted only if the owner added them via /addauth or /addsudo.
    """
    if is_owner(user_id):
        return True
    if not user_id:
        return False
    return db.get_auth_user_role(int(user_id)) in ("auth", "sudo")
