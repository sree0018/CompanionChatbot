"""MongoDB access: users and chat history."""
import hmac
import re
from datetime import datetime, timedelta, timezone

from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash

USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 8
MAX_MESSAGE_LEN = 1000


class UsernameTaken(Exception):
    pass


class Storage:
    def __init__(self, db):
        self.users = db["users"]
        self.messages = db["messages"]
        # Indexes are created once and are idempotent. The unique one makes
        # "username already exists" race-proof (two signups at once can't both win).
        self.users.create_index("username", unique=True)
        self.messages.create_index([("username", ASCENDING), ("ts", ASCENDING)])

    # -- users ---------------------------------------------------------------
    @staticmethod
    def normalize_username(raw: str) -> str:
        return (raw or "").strip().lower()

    def create_user(self, username: str, password: str) -> None:
        try:
            self.users.insert_one(
                {
                    "username": username,
                    "password_hash": generate_password_hash(password),
                    "created_at": datetime.now(timezone.utc),
                }
            )
        except DuplicateKeyError:
            raise UsernameTaken(username)

    def verify_user(self, raw_username: str, password: str) -> str | None:
        """Return the stored username if the credentials are right, else None."""
        # Old accounts may have mixed-case names, so accept the exact spelling too.
        candidates = [self.normalize_username(raw_username), (raw_username or "").strip()]
        user = self.users.find_one({"username": {"$in": candidates}})
        if not user:
            # Hash anyway so "no such user" and "wrong password" take similar time.
            check_password_hash(_DUMMY_HASH, password)
            return None

        if "password_hash" in user:
            return user["username"] if check_password_hash(user["password_hash"], password) else None

        # Legacy accounts from the old app stored the password as plain text.
        # If it matches, upgrade the record to a hash on the spot.
        legacy = user.get("password")
        if isinstance(legacy, str) and hmac.compare_digest(legacy.encode(), password.encode()):
            self.users.update_one(
                {"_id": user["_id"]},
                {"$set": {"password_hash": generate_password_hash(password)}, "$unset": {"password": ""}},
            )
            return user["username"]
        return None

    # -- chat history ----------------------------------------------------------
    def add_message(self, username: str, role: str, text: str) -> None:
        self.messages.insert_one(
            {"username": username, "role": role, "text": text, "ts": datetime.now(timezone.utc)}
        )

    def add_exchange(self, username: str, user_text: str, bot_text: str) -> None:
        """Save a user message and the bot's reply. Mongo timestamps only have millisecond
        precision, so give the reply an explicit later timestamp to keep the order stable."""
        now = datetime.now(timezone.utc)
        self.messages.insert_many(
            [
                {"username": username, "role": "user", "text": user_text, "ts": now},
                {"username": username, "role": "bot", "text": bot_text, "ts": now + timedelta(milliseconds=1)},
            ]
        )

    def recent_messages(self, username: str, limit: int = 50) -> list[dict]:
        """Last `limit` messages, oldest first."""
        cursor = self.messages.find({"username": username}, {"_id": 0, "role": 1, "text": 1}).sort(
            [("ts", DESCENDING), ("_id", DESCENDING)]
        ).limit(limit)
        return list(reversed(list(cursor)))

    def clear_messages(self, username: str) -> int:
        return self.messages.delete_many({"username": username}).deleted_count


_DUMMY_HASH = generate_password_hash("not-a-real-password")
