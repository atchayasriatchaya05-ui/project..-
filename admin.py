from datetime import date
import db


def get_admin_by_id(admin_id: int):
    return db.fetch_one(
        """
        SELECT admin_id, username, full_name, email, password_hash, is_active, last_login, created_at
        FROM admins
        WHERE admin_id = %s
        """,
        (admin_id,),
    )


def get_admin_by_username(username: str):
    return db.fetch_one(
        """
        SELECT admin_id, username, full_name, email, password_hash, is_active, last_login, created_at
        FROM admins
        WHERE username = %s
        """,
        (username.strip(),),
    )


def get_admin_by_email(email: str):
    return db.fetch_one(
        """
        SELECT admin_id, username, full_name, email, password_hash, is_active, last_login, created_at
        FROM admins
        WHERE email = %s
        """,
        (email.strip().lower(),),
    )


def create_admin(username: str, full_name: str, email: str, password_hash: str) -> int:
    return db.execute(
        """
        INSERT INTO admins (username, full_name, email, password_hash, is_active)
        VALUES (%s, %s, %s, %s, 1)
        """,
        (username.strip(), full_name.strip(), email.strip().lower(), password_hash),
        return_lastrowid=True,
    )


def update_admin_login(admin_id: int):
    db.execute("UPDATE admins SET last_login = NOW() WHERE admin_id = %s", (admin_id,))


def update_admin_profile(admin_id: int, full_name: str, email: str):
    db.execute(
        "UPDATE admins SET full_name = %s, email = %s WHERE admin_id = %s",
        (full_name.strip(), email.strip().lower(), admin_id),
    )


def update_admin_password(admin_id: int, password_hash: str):
    db.execute(
        "UPDATE admins SET password_hash = %s WHERE admin_id = %s",
        (password_hash, admin_id),
    )


def log_activity(
    actor_role: str,
    actor_id,
    actor_name: str,
    action: str,
    task_id=None,
    student_id=None,
    old_status=None,
    new_status=None,
    details=None,
):
    db.execute(
        """
        INSERT INTO task_activity_logs
            (task_id, student_id, actor_role, actor_id, actor_name, action, old_status, new_status, details)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (task_id, student_id, actor_role, actor_id, actor_name, action, old_status, new_status, details),
    )


def get_activity_logs(limit: int = 100, action_filter: str = "", search: str = ""):
    where = ["1=1"]
    params = []
    if action_filter:
        where.append("l.action = %s")
        params.append(action_filter)
    if search:
        like = f"%{search.strip()}%"
        where.append("(l.actor_name LIKE %s OR l.details LIKE %s OR t.title LIKE %s OR s.full_name LIKE %s)")
        params.extend([like, like, like, like])
    params.append(int(limit))
    return db.fetch_all(
        f"""
        SELECT l.*, t.title AS task_title, s.full_name AS student_name, s.student_code
        FROM task_activity_logs l
        LEFT JOIN tasks t ON t.task_id = l.task_id
        LEFT JOIN students s ON s.id = l.student_id
        WHERE {' AND '.join(where)}
        ORDER BY l.created_at DESC, l.log_id DESC
        LIMIT %s
        """,
        tuple(params),
    )


def get_admin_dashboard_overview(late_counts_as_attended: bool = True):
    today = date.today().isoformat()
    student_stats = db.fetch_one(
        """
        SELECT
            COUNT(*) AS total_students,
            SUM(CASE WHEN account_status = 'Active' THEN 1 ELSE 0 END) AS active_students,
            SUM(CASE WHEN account_status = 'Inactive' THEN 1 ELSE 0 END) AS inactive_students
        FROM students
        """
    ) or {}

    task_stats = db.fetch_one(
        """
        SELECT
            COUNT(*) AS total_assigned,
            SUM(CASE WHEN stp.status = 'Completed' THEN 1 ELSE 0 END) AS total_completed,
            SUM(CASE WHEN stp.status = 'Pending' THEN 1 ELSE 0 END) AS total_pending,
            SUM(CASE WHEN stp.status = 'In Progress' THEN 1 ELSE 0 END) AS total_in_progress,
            SUM(CASE WHEN stp.status != 'Completed' AND t.deadline < %s THEN 1 ELSE 0 END) AS total_overdue
        FROM student_task_progress stp
        JOIN tasks t ON t.task_id = stp.task_id
        """,
        (today,),
    ) or {}

    task_def_stats = db.fetch_one("SELECT COUNT(*) AS total_tasks FROM tasks") or {}

    total_assigned = int(task_stats.get("total_assigned") or 0)
    total_completed = int(task_stats.get("total_completed") or 0)
    total_pending = int(task_stats.get("total_pending") or 0)
    total_in_progress = int(task_stats.get("total_in_progress") or 0)
    total_overdue = int(task_stats.get("total_overdue") or 0)
    completion_pct = round((total_completed / total_assigned) * 100, 1) if total_assigned > 0 else 0.0

    att_stats = db.fetch_one(
        """
        SELECT
            COUNT(*) AS total_records,
            SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN status = 'Late' THEN 1 ELSE 0 END) AS late_count,
            SUM(CASE WHEN status = 'Absent' THEN 1 ELSE 0 END) AS absent_count
        FROM attendance
        """
    ) or {}

    att_today = db.fetch_one(
        """
        SELECT
            COUNT(*) AS marked_today,
            SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) AS present_today,
            SUM(CASE WHEN status = 'Late' THEN 1 ELSE 0 END) AS late_today,
            SUM(CASE WHEN status = 'Absent' THEN 1 ELSE 0 END) AS absent_today
        FROM attendance
        WHERE attendance_date = %s
        """,
        (today,),
    ) or {}

    att_total = int(att_stats.get("total_records") or 0)
    att_present = int(att_stats.get("present_count") or 0)
    att_late = int(att_stats.get("late_count") or 0)
    att_absent = int(att_stats.get("absent_count") or 0)
    attended = att_present + (att_late if late_counts_as_attended else 0)
    att_pct = round((attended / att_total) * 100, 1) if att_total > 0 else 0.0

    return {
        "total_students": int(student_stats.get("total_students") or 0),
        "active_students": int(student_stats.get("active_students") or 0),
        "inactive_students": int(student_stats.get("inactive_students") or 0),
        "total_tasks": int(task_def_stats.get("total_tasks") or 0),
        "total_assigned": total_assigned,
        "total_completed": total_completed,
        "total_pending": total_pending,
        "total_in_progress": total_in_progress,
        "total_pending_all": total_pending + total_in_progress,
        "total_overdue": total_overdue,
        "overall_completion_pct": completion_pct,
        "attendance_pct": att_pct,
        "att_present": att_present,
        "att_late": att_late,
        "att_absent": att_absent,
        "att_marked_today": int(att_today.get("marked_today") or 0),
        "att_present_today": int(att_today.get("present_today") or 0),
        "att_late_today": int(att_today.get("late_today") or 0),
        "att_absent_today": int(att_today.get("absent_today") or 0),
    }
