"""MongoDB access: users and chat history."""
import hmac
import re
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash

USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 8
MAX_MESSAGE_LEN = 1000
MAX_NOTE_LEN = 200
MAX_FACT_LEN = 200
MAX_FACTS = 50


class UsernameTaken(Exception):
    pass


class Storage:
    def __init__(self, db):
        self.users = db["users"]
        self.messages = db["messages"]
        self.moods = db["moods"]
        self.memories = db["memories"]
        self.events = db["events"]
        # Indexes are created once and are idempotent. The unique one makes
        # "username already exists" race-proof (two signups at once can't both win).
        self.users.create_index("username", unique=True)
        self.messages.create_index([("username", ASCENDING), ("ts", ASCENDING)])
        self.moods.create_index([("username", ASCENDING), ("ts", ASCENDING)])
        self.memories.create_index([("username", ASCENDING)])
        self.events.create_index([("kind", ASCENDING), ("ts", ASCENDING)])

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

    def add_exchange(self, username: str, user_text: str, bot_text: str, emotion: dict | None = None) -> None:
        """Save a user message and the bot's reply. Mongo timestamps only have millisecond
        precision, so give the reply an explicit later timestamp to keep the order stable.
        `emotion` is the small summary from the emotion model (top feelings, valence), not raw scores."""
        now = datetime.now(timezone.utc)
        user_doc = {"username": username, "role": "user", "text": user_text, "ts": now}
        if emotion:
            user_doc["emotion"] = emotion
        self.messages.insert_many(
            [user_doc, {"username": username, "role": "bot", "text": bot_text, "ts": now + timedelta(milliseconds=1)}]
        )

    def count_user_messages_since(self, username: str, since: datetime) -> int:
        return self.messages.count_documents({"username": username, "role": "user", "ts": {"$gte": since}})

    def emotion_timeline(self, username: str, days: int = 14) -> list[dict]:
        """One entry per day with at least one analysed message: average valence and the most common feeling."""
        since = datetime.now(timezone.utc) - timedelta(days=days)
        cursor = self.messages.find(
            {"username": username, "role": "user", "ts": {"$gte": since}, "emotion": {"$exists": True}},
            {"_id": 0, "ts": 1, "emotion": 1},
        ).sort("ts", ASCENDING)
        per_day: dict[str, dict] = {}
        for doc in cursor:
            day = doc["ts"].replace(tzinfo=timezone.utc).date().isoformat()
            entry = per_day.setdefault(day, {"valence": [], "feelings": {}})
            entry["valence"].append(doc["emotion"]["valence"])
            for label, p in doc["emotion"]["top"]:
                if label != "neutral":
                    entry["feelings"][label] = entry["feelings"].get(label, 0.0) + p
        return [
            {"date": day, "messages": len(e["valence"]), "valence": round(sum(e["valence"]) / len(e["valence"]), 2),
             "feeling": max(e["feelings"], key=e["feelings"].get) if e["feelings"] else "neutral"}
            for day, e in per_day.items()
        ]

    # -- safety events (no user identifiers: only a kind and a time) --------------------
    def record_event(self, kind: str) -> None:
        self.events.insert_one({"kind": kind, "ts": datetime.now(timezone.utc)})

    def count_events(self, kind: str, days: int = 365) -> int:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        return self.events.count_documents({"kind": kind, "ts": {"$gte": since}})

    def recent_messages(self, username: str, limit: int = 50) -> list[dict]:
        """Last `limit` messages, oldest first."""
        cursor = self.messages.find({"username": username}, {"_id": 0, "role": 1, "text": 1}).sort(
            [("ts", DESCENDING), ("_id", DESCENDING)]
        ).limit(limit)
        return list(reversed(list(cursor)))

    def clear_messages(self, username: str) -> int:
        return self.messages.delete_many({"username": username}).deleted_count

    # -- mood tracker ------------------------------------------------------------
    def add_mood(self, username: str, score: int, note: str = "") -> None:
        if not 1 <= score <= 5:
            raise ValueError("mood score must be between 1 and 5")
        self.moods.insert_one(
            {"username": username, "score": int(score), "note": note.strip()[:MAX_NOTE_LEN],
             "ts": datetime.now(timezone.utc)}
        )

    def recent_moods(self, username: str, days: int = 30) -> list[dict]:
        """Mood entries from the last `days` days, oldest first, with ISO timestamps (UTC)."""
        since = datetime.now(timezone.utc) - timedelta(days=days)
        cursor = self.moods.find({"username": username, "ts": {"$gte": since}}, {"_id": 0}).sort("ts", ASCENDING)
        return [
            {"score": m["score"], "note": m["note"], "ts": m["ts"].replace(tzinfo=timezone.utc).isoformat()}
            for m in cursor
        ]

    # -- long-term memory --------------------------------------------------------
    def add_memory(self, username: str, fact: str) -> bool:
        """Remember a fact. Returns False if empty, already known, or the per-user limit is reached."""
        fact = fact.strip()[:MAX_FACT_LEN]
        if not fact or self.memories.find_one({"username": username, "fact": fact}):
            return False
        if self.memories.count_documents({"username": username}) >= MAX_FACTS:
            return False
        self.memories.insert_one({"username": username, "fact": fact, "ts": datetime.now(timezone.utc)})
        return True

    def list_memories(self, username: str) -> list[dict]:
        cursor = self.memories.find({"username": username}).sort([("ts", ASCENDING), ("_id", ASCENDING)])
        return [{"id": str(m["_id"]), "fact": m["fact"]} for m in cursor]

    def delete_memory(self, username: str, memory_id: str) -> bool:
        try:
            oid = ObjectId(memory_id)
        except (InvalidId, TypeError):
            return False
        # Filtering by username too means nobody can delete someone else's memory by guessing ids.
        return self.memories.delete_one({"_id": oid, "username": username}).deleted_count == 1

    def clear_memories(self, username: str) -> int:
        return self.memories.delete_many({"username": username}).deleted_count


_DUMMY_HASH = generate_password_hash("not-a-real-password")
