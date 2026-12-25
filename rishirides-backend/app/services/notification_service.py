from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError

from app.database import db


async def create_notification(user_id, event_id: str, title: str, body: str) -> None:
    try:
        await db.notifications.update_one(
            {"event_id": event_id},
            {"$setOnInsert": {
                "event_id": event_id,
                "user_id": str(user_id),
                "title": title,
                "body": body,
                "read": False,
                "created_at": datetime.now(timezone.utc),
            }},
            upsert=True,
        )
    except DuplicateKeyError:
        return
