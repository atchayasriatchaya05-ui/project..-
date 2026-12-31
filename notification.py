import db


def create_notification(
    recipient_role: str,
    recipient_id: int,
    notif_type: str,
    title: str,
    message: str,
    task_id=None,
    dedup_key=None,
):
    """Insert a notification while silently ignoring duplicates via dedup_key."""
    if dedup_key:
        existing = db.fetch_one(
            "SELECT notification_id FROM notifications WHERE dedup_key = %s",
            (dedup_key,),
        )
        if existing:
            return existing["notification_id"]
    return db.execute(
        """
        INSERT INTO notifications
            (recipient_role, recipient_id, task_id, notif_type, title, message, dedup_key)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (recipient_role, int(recipient_id), task_id, notif_type, title[:150], message, dedup_key),
        return_lastrowid=True,
    )


def get_notifications(recipient_role: str, recipient_id: int, unread_only: bool = False, limit: int = 50):
    where = ["recipient_role = %s", "recipient_id = %s"]
    params = [recipient_role, int(recipient_id)]
    if unread_only:
        where.append("is_read = 0")
    params.append(int(limit))
    return db.fetch_all(
        f"""
        SELECT n.*, t.title AS task_title
        FROM notifications n
        LEFT JOIN tasks t ON t.task_id = n.task_id
        WHERE {' AND '.join(where)}
        ORDER BY n.created_at DESC, n.notification_id DESC
        LIMIT %s
        """,
        tuple(params),
    )


def count_unread(recipient_role: str, recipient_id: int) -> int:
    row = db.fetch_one(
        """
        SELECT COUNT(*) AS cnt
        FROM notifications
        WHERE recipient_role = %s AND recipient_id = %s AND is_read = 0
        """,
        (recipient_role, int(recipient_id)),
    )
    return int((row or {}).get("cnt") or 0)


def mark_read(notification_id: int, recipient_role: str, recipient_id: int):
    db.execute(
        """
        UPDATE notifications
        SET is_read = 1
        WHERE notification_id = %s AND recipient_role = %s AND recipient_id = %s
        """,
        (notification_id, recipient_role, int(recipient_id)),
    )


def mark_all_read(recipient_role: str, recipient_id: int):
    db.execute(
        """
        UPDATE notifications
        SET is_read = 1
        WHERE recipient_role = %s AND recipient_id = %s AND is_read = 0
        """,
        (recipient_role, int(recipient_id)),
    )
