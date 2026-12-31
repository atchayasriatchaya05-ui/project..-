from datetime import date, timedelta
import db
from models.admin import log_activity
from models.notification import create_notification


def create_task(title: str, description: str, deadline: str, priority: str, admin_id: int, admin_name: str) -> int:
    task_id = db.execute(
        """
        INSERT INTO tasks (title, description, deadline, priority, created_by)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (title.strip(), (description or "").strip() or None, deadline, priority, admin_id),
        return_lastrowid=True,
    )
    log_activity(
        actor_role="admin",
        actor_id=admin_id,
        actor_name=admin_name,
        action="task_created",
        task_id=task_id,
        details=f"Created task '{title.strip()}' (Priority: {priority}, Deadline: {deadline}).",
    )
    return task_id


def update_task(task_id: int, title: str, description: str, deadline: str, priority: str, admin_id: int, admin_name: str):
    db.execute(
        """
        UPDATE tasks
        SET title = %s, description = %s, deadline = %s, priority = %s
        WHERE task_id = %s
        """,
        (title.strip(), (description or "").strip() or None, deadline, priority, task_id),
    )
    log_activity(
        actor_role="admin",
        actor_id=admin_id,
        actor_name=admin_name,
        action="task_updated",
        task_id=task_id,
        details=f"Updated task '{title.strip()}' (Priority: {priority}, Deadline: {deadline}).",
    )


def delete_task(task_id: int, admin_id: int, admin_name: str):
    task = get_task_by_id(task_id)
    title = task["title"] if task else f"Task #{task_id}"
    log_activity(
        actor_role="admin",
        actor_id=admin_id,
        actor_name=admin_name,
        action="task_deleted",
        task_id=None,
        details=f"Deleted task '{title}' (former ID #{task_id}).",
    )
    db.execute("DELETE FROM tasks WHERE task_id = %s", (task_id,))


def get_task_by_id(task_id: int):
    return db.fetch_one(
        """
        SELECT t.*, a.full_name AS created_by_name
        FROM tasks t
        LEFT JOIN admins a ON a.admin_id = t.created_by
        WHERE t.task_id = %s
        """,
        (task_id,),
    )


def assign_task_to_students(task_id: int, student_ids: list, admin_id: int, admin_name: str) -> int:
    """Assign task to a list of student IDs without duplicating existing assignments."""
    if not student_ids:
        return 0
    task = get_task_by_id(task_id)
    if not task:
        return 0

    added = 0
    unique_ids = sorted({int(sid) for sid in student_ids if str(sid).isdigit()})
    for sid in unique_ids:
        existing = db.fetch_one(
            "SELECT progress_id FROM student_task_progress WHERE task_id = %s AND student_id = %s",
            (task_id, sid),
        )
        if existing:
            continue
        db.execute(
            """
            INSERT INTO student_task_progress (task_id, student_id, status, progress_percent)
            VALUES (%s, %s, 'Pending', 0)
            """,
            (task_id, sid),
        )
        added += 1
        d_str = task["deadline"].strftime("%b %d, %Y") if hasattr(task["deadline"], "strftime") else str(task["deadline"])
        create_notification(
            recipient_role="student",
            recipient_id=sid,
            task_id=task_id,
            notif_type="task_assigned",
            title="New Task Assigned",
            message=f"You have been assigned '{task['title']}' (Priority: {task['priority']}, Due: {d_str}).",
            dedup_key=f"assigned:student:{sid}:task:{task_id}",
        )

    if added > 0:
        log_activity(
            actor_role="admin",
            actor_id=admin_id,
            actor_name=admin_name,
            action="task_assigned",
            task_id=task_id,
            details=f"Assigned '{task['title']}' to {added} student(s).",
        )
    return added


def remove_student_assignment(task_id: int, student_id: int, admin_id: int, admin_name: str):
    db.execute(
        "DELETE FROM student_task_progress WHERE task_id = %s AND student_id = %s",
        (task_id, student_id),
    )
    log_activity(
        actor_role="admin",
        actor_id=admin_id,
        actor_name=admin_name,
        action="assignment_removed",
        task_id=task_id,
        student_id=student_id,
        details=f"Unassigned student ID #{student_id} from task #{task_id}.",
    )


def list_all_tasks(search: str = "", priority: str = ""):
    where = ["1=1"]
    params = []
    if search:
        like = f"%{search.strip()}%"
        where.append("(t.title LIKE %s OR t.description LIKE %s)")
        params.extend([like, like])
    if priority in ("Low", "Medium", "High"):
        where.append("t.priority = %s")
        params.append(priority)

    today = date.today().isoformat()
    rows = db.fetch_all(
        f"""
        SELECT
            t.*,
            a.full_name AS created_by_name,
            COUNT(stp.progress_id) AS assigned_count,
            SUM(CASE WHEN stp.status = 'Completed' THEN 1 ELSE 0 END) AS completed_count,
            SUM(CASE WHEN stp.status = 'In Progress' THEN 1 ELSE 0 END) AS in_progress_count,
            SUM(CASE WHEN stp.status = 'Pending' THEN 1 ELSE 0 END) AS pending_count,
            SUM(CASE WHEN stp.status != 'Completed' AND t.deadline < %s THEN 1 ELSE 0 END) AS overdue_count
        FROM tasks t
        LEFT JOIN admins a ON a.admin_id = t.created_by
        LEFT JOIN student_task_progress stp ON stp.task_id = t.task_id
        WHERE {' AND '.join(where)}
        GROUP BY t.task_id
        ORDER BY t.deadline ASC, t.created_at DESC
        """,
        tuple([today] + params),
    )
    today_date = date.today()
    for r in rows:
        assigned = int(r["assigned_count"] or 0)
        done = int(r["completed_count"] or 0)
        r["assigned_count"] = assigned
        r["completed_count"] = done
        r["in_progress_count"] = int(r["in_progress_count"] or 0)
        r["pending_count"] = int(r["pending_count"] or 0)
        r["overdue_count"] = int(r["overdue_count"] or 0)
        r["completion_pct"] = round((done / assigned) * 100, 1) if assigned > 0 else 0.0
        dl = r["deadline"] if isinstance(r["deadline"], date) else date.fromisoformat(str(r["deadline"]))
        r["is_past_due"] = dl < today_date
    return rows


def get_task_assignments(task_id: int):
    today_date = date.today()
    rows = db.fetch_all(
        """
        SELECT stp.*, s.student_code, s.full_name, s.email, s.department, s.year_of_study,
               t.deadline
        FROM student_task_progress stp
        JOIN students s ON s.id = stp.student_id
        JOIN tasks t ON t.task_id = stp.task_id
        WHERE stp.task_id = %s
        ORDER BY s.full_name ASC
        """,
        (task_id,),
    )
    for r in rows:
        dl = r["deadline"] if isinstance(r["deadline"], date) else date.fromisoformat(str(r["deadline"]))
        r["is_overdue"] = (r["status"] != "Completed") and (dl < today_date)
    return rows


def get_student_tasks(student_id: int, status_filter: str = "", priority_filter: str = "", search: str = ""):
    where = ["stp.student_id = %s"]
    params = [student_id]
    today_date = date.today()
    today_iso = today_date.isoformat()

    if status_filter == "Overdue":
        where.append("stp.status != 'Completed' AND t.deadline < %s")
        params.append(today_iso)
    elif status_filter in ("Pending", "In Progress", "Completed"):
        where.append("stp.status = %s")
        params.append(status_filter)

    if priority_filter in ("Low", "Medium", "High"):
        where.append("t.priority = %s")
        params.append(priority_filter)

    if search:
        like = f"%{search.strip()}%"
        where.append("(t.title LIKE %s OR t.description LIKE %s)")
        params.extend([like, like])

    rows = db.fetch_all(
        f"""
        SELECT
            stp.progress_id, stp.task_id, stp.student_id, stp.status,
            stp.progress_percent, stp.completion_notes, stp.started_at,
            stp.completed_at, stp.assigned_at, stp.updated_at,
            t.title, t.description, t.deadline, t.priority
        FROM student_task_progress stp
        JOIN tasks t ON t.task_id = stp.task_id
        WHERE {' AND '.join(where)}
        ORDER BY
            CASE WHEN stp.status = 'Completed' THEN 1 ELSE 0 END ASC,
            t.deadline ASC,
            FIELD(t.priority, 'High', 'Medium', 'Low')
        """,
        tuple(params),
    )
    for r in rows:
        dl = r["deadline"] if isinstance(r["deadline"], date) else date.fromisoformat(str(r["deadline"]))
        delta = (dl - today_date).days
        r["days_remaining"] = delta
        r["is_overdue"] = (r["status"] != "Completed") and (delta < 0)
        r["is_due_soon"] = (r["status"] != "Completed") and (0 <= delta <= 2)
    return rows


def update_student_task_progress(
    progress_id: int,
    student_id: int,
    student_name: str,
    new_status: str,
    progress_percent: int,
    completion_notes: str,
):
    """
    Student-only safe update. Scoped strictly to progress_id AND student_id.
    Cannot modify task title, description, deadline, priority, or assignments.
    """
    row = db.fetch_one(
        """
        SELECT stp.*, t.title, t.created_by
        FROM student_task_progress stp
        JOIN tasks t ON t.task_id = stp.task_id
        WHERE stp.progress_id = %s AND stp.student_id = %s
        """,
        (progress_id, student_id),
    )
    if not row:
        return False, "Task assignment not found."

    if new_status not in ("Pending", "In Progress", "Completed"):
        return False, "Invalid task status."

    pct = max(0, min(100, int(progress_percent)))
    if new_status == "Completed":
        pct = 100
    elif new_status == "Pending" and pct == 100:
        pct = 0
    elif new_status == "In Progress" and pct == 0:
        pct = 25
    elif new_status == "In Progress" and pct == 100:
        new_status = "Completed"

    old_status = row["status"]
    notes = (completion_notes or "").strip() or None

    db.execute(
        """
        UPDATE student_task_progress
        SET status = %s,
            progress_percent = %s,
            completion_notes = %s,
            started_at = CASE
                WHEN %s IN ('In Progress', 'Completed') AND started_at IS NULL THEN NOW()
                ELSE started_at
            END,
            completed_at = CASE
                WHEN %s = 'Completed' THEN COALESCE(completed_at, NOW())
                ELSE NULL
            END
        WHERE progress_id = %s AND student_id = %s
        """,
        (new_status, pct, notes, new_status, new_status, progress_id, student_id),
    )

    log_activity(
        actor_role="student",
        actor_id=student_id,
        actor_name=student_name,
        action="status_updated" if old_status != new_status else "progress_updated",
        task_id=row["task_id"],
        student_id=student_id,
        old_status=old_status,
        new_status=new_status,
        details=f"Updated '{row['title']}' ({old_status} -> {new_status}, {pct}%)."
        + (f" Notes: {notes}" if notes else ""),
    )

    if new_status == "Completed" and old_status != "Completed":
        create_notification(
            recipient_role="student",
            recipient_id=student_id,
            task_id=row["task_id"],
            notif_type="task_completed",
            title="Task Completed!",
            message=f"Great work! You completed '{row['title']}'.",
            dedup_key=f"completed:student:{student_id}:task:{row['task_id']}",
        )
        if row.get("created_by"):
            create_notification(
                recipient_role="admin",
                recipient_id=row["created_by"],
                task_id=row["task_id"],
                notif_type="task_completed",
                title="Student Completed Task",
                message=f"{student_name} completed '{row['title']}'.",
                dedup_key=None,
            )

    return True, "Task status updated successfully."


def get_student_task_history_logs(student_id: int, limit: int = 80):
    return db.fetch_all(
        """
        SELECT l.*, t.title AS task_title
        FROM task_activity_logs l
        LEFT JOIN tasks t ON t.task_id = l.task_id
        WHERE l.student_id = %s
        ORDER BY l.created_at DESC, l.log_id DESC
        LIMIT %s
        """,
        (student_id, int(limit)),
    )


def get_task_activity_logs(task_id: int, limit: int = 80):
    return db.fetch_all(
        """
        SELECT l.*, s.full_name AS student_name, s.student_code
        FROM task_activity_logs l
        LEFT JOIN students s ON s.id = l.student_id
        WHERE l.task_id = %s
        ORDER BY l.created_at DESC, l.log_id DESC
        LIMIT %s
        """,
        (task_id, int(limit)),
    )


def get_student_analytics(student_id: int):
    """Real database-driven series for all 5 student dashboard Chart.js charts."""
    today = date.today()

    # 1. Daily task completions (last 14 days)
    daily_start = today - timedelta(days=13)
    daily_rows = db.fetch_all(
        """
        SELECT DATE(completed_at) AS d, COUNT(*) AS cnt
        FROM student_task_progress
        WHERE student_id = %s AND status = 'Completed' AND completed_at >= %s
        GROUP BY DATE(completed_at)
        """,
        (student_id, daily_start.isoformat()),
    )
    daily_map = {str(r["d"]): int(r["cnt"]) for r in daily_rows}
    daily_labels, daily_values = [], []
    for i in range(14):
        d = daily_start + timedelta(days=i)
        daily_labels.append(d.strftime("%b %d"))
        daily_values.append(daily_map.get(d.isoformat(), 0))

    # 2. Weekly progress (last 6 weeks)
    weekly_labels, weekly_completed, weekly_assigned = [], [], []
    for w in range(5, -1, -1):
        w_end = today - timedelta(days=w * 7)
        w_start = w_end - timedelta(days=6)
        row_c = db.fetch_one(
            """
            SELECT COUNT(*) AS cnt
            FROM student_task_progress
            WHERE student_id = %s AND status = 'Completed'
              AND DATE(completed_at) BETWEEN %s AND %s
            """,
            (student_id, w_start.isoformat(), w_end.isoformat()),
        ) or {}
        row_a = db.fetch_one(
            """
            SELECT COUNT(*) AS cnt
            FROM student_task_progress
            WHERE student_id = %s
              AND DATE(assigned_at) BETWEEN %s AND %s
            """,
            (student_id, w_start.isoformat(), w_end.isoformat()),
        ) or {}
        weekly_labels.append(f"{w_start.strftime('%b %d')}")
        weekly_completed.append(int(row_c.get("cnt") or 0))
        weekly_assigned.append(int(row_a.get("cnt") or 0))

    # 3. Monthly performance (last 6 months)
    monthly_labels, monthly_pct = [], []
    cur_y, cur_m = today.year, today.month
    months = []
    for _ in range(6):
        months.append((cur_y, cur_m))
        cur_m -= 1
        if cur_m == 0:
            cur_m = 12
            cur_y -= 1
    months.reverse()
    for y, m in months:
        ym = f"{y:04d}-{m:02d}"
        row = db.fetch_one(
            """
            SELECT
                COUNT(stp.progress_id) AS assigned,
                SUM(CASE WHEN stp.status = 'Completed' THEN 1 ELSE 0 END) AS completed
            FROM student_task_progress stp
            JOIN tasks t ON t.task_id = stp.task_id
            WHERE stp.student_id = %s AND DATE_FORMAT(t.deadline, '%Y-%m') = %s
            """,
            (student_id, ym),
        ) or {}
        assigned = int(row.get("assigned") or 0)
        done = int(row.get("completed") or 0)
        monthly_labels.append(date(y, m, 1).strftime("%b %Y"))
        monthly_pct.append(round((done / assigned) * 100, 1) if assigned > 0 else 0.0)

    # 4. Completed vs Pending vs In Progress vs Overdue
    status_row = db.fetch_one(
        """
        SELECT
            SUM(CASE WHEN stp.status = 'Completed' THEN 1 ELSE 0 END) AS completed,
            SUM(CASE WHEN stp.status = 'In Progress' AND t.deadline >= %s THEN 1 ELSE 0 END) AS in_progress,
            SUM(CASE WHEN stp.status = 'Pending' AND t.deadline >= %s THEN 1 ELSE 0 END) AS pending,
            SUM(CASE WHEN stp.status != 'Completed' AND t.deadline < %s THEN 1 ELSE 0 END) AS overdue
        FROM student_task_progress stp
        JOIN tasks t ON t.task_id = stp.task_id
        WHERE stp.student_id = %s
        """,
        (today.isoformat(), today.isoformat(), today.isoformat(), student_id),
    ) or {}

    # 5. Priority distribution
    prio_rows = db.fetch_all(
        """
        SELECT t.priority, COUNT(*) AS cnt
        FROM student_task_progress stp
        JOIN tasks t ON t.task_id = stp.task_id
        WHERE stp.student_id = %s
        GROUP BY t.priority
        """,
        (student_id,),
    )
    prio_map = {"High": 0, "Medium": 0, "Low": 0}
    for r in prio_rows:
        if r["priority"] in prio_map:
            prio_map[r["priority"]] = int(r["cnt"])

    return {
        "daily": {"labels": daily_labels, "values": daily_values},
        "weekly": {"labels": weekly_labels, "completed": weekly_completed, "assigned": weekly_assigned},
        "monthly": {"labels": monthly_labels, "values": monthly_pct},
        "status": {
            "labels": ["Completed", "In Progress", "Pending", "Overdue"],
            "values": [
                int(status_row.get("completed") or 0),
                int(status_row.get("in_progress") or 0),
                int(status_row.get("pending") or 0),
                int(status_row.get("overdue") or 0),
            ],
        },
        "priority": {
            "labels": ["High", "Medium", "Low"],
            "values": [prio_map["High"], prio_map["Medium"], prio_map["Low"]],
        },
    }


def get_admin_analytics():
    """Real DB-driven analytics for admin dashboard charts."""
    today = date.today()
    daily_start = today - timedelta(days=13)
    comp_rows = db.fetch_all(
        """
        SELECT DATE(completed_at) AS d, COUNT(*) AS cnt
        FROM student_task_progress
        WHERE status = 'Completed' AND completed_at >= %s
        GROUP BY DATE(completed_at)
        """,
        (daily_start.isoformat(),),
    )
    comp_map = {str(r["d"]): int(r["cnt"]) for r in comp_rows}
    daily_labels, daily_completed = [], []
    for i in range(14):
        d = daily_start + timedelta(days=i)
        daily_labels.append(d.strftime("%b %d"))
        daily_completed.append(comp_map.get(d.isoformat(), 0))

    att_rows = db.fetch_all(
        """
        SELECT attendance_date AS d,
               SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) AS present_cnt,
               SUM(CASE WHEN status = 'Late' THEN 1 ELSE 0 END) AS late_cnt,
               SUM(CASE WHEN status = 'Absent' THEN 1 ELSE 0 END) AS absent_cnt
        FROM attendance
        WHERE attendance_date >= %s
        GROUP BY attendance_date
        ORDER BY attendance_date ASC
        """,
        (daily_start.isoformat(),),
    )
    att_labels = [
        (r["d"].strftime("%b %d") if hasattr(r["d"], "strftime") else str(r["d"])) for r in att_rows
    ]
    att_present = [int(r["present_cnt"] or 0) for r in att_rows]
    att_late = [int(r["late_cnt"] or 0) for r in att_rows]
    att_absent = [int(r["absent_cnt"] or 0) for r in att_rows]

    dept_rows = db.fetch_all(
        """
        SELECT
            s.department,
            COUNT(stp.progress_id) AS assigned,
            SUM(CASE WHEN stp.status = 'Completed' THEN 1 ELSE 0 END) AS completed
        FROM students s
        LEFT JOIN student_task_progress stp ON stp.student_id = s.id
        WHERE s.account_status = 'Active'
        GROUP BY s.department
        ORDER BY s.department ASC
        """
    )
    dept_labels, dept_pct = [], []
    for r in dept_rows:
        assigned = int(r["assigned"] or 0)
        done = int(r["completed"] or 0)
        dept_labels.append(r["department"])
        dept_pct.append(round((done / assigned) * 100, 1) if assigned > 0 else 0.0)

    return {
        "daily_completions": {"labels": daily_labels, "values": daily_completed},
        "attendance_trend": {
            "labels": att_labels,
            "present": att_present,
            "late": att_late,
            "absent": att_absent,
        },
        "department_completion": {"labels": dept_labels, "values": dept_pct},
    }
