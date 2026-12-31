from datetime import date
import db


def get_student_by_id(student_id: int):
    return db.fetch_one(
        """
        SELECT id, student_code, full_name, email, password_hash, department,
               year_of_study, contact_number, account_status, last_login,
               created_at, updated_at
        FROM students
        WHERE id = %s
        """,
        (student_id,),
    )


def get_student_by_code(student_code: str):
    return db.fetch_one(
        "SELECT * FROM students WHERE student_code = %s",
        (student_code.strip().upper(),),
    )


def get_student_by_email(email: str):
    return db.fetch_one(
        "SELECT * FROM students WHERE email = %s",
        (email.strip().lower(),),
    )


def get_student_by_identifier(identifier: str):
    """Look up student by email OR student_code."""
    ident = (identifier or "").strip()
    if "@" in ident:
        return get_student_by_email(ident)
    return db.fetch_one(
        "SELECT * FROM students WHERE student_code = %s OR email = %s",
        (ident.upper(), ident.lower()),
    )


def create_student(
    student_code: str,
    full_name: str,
    email: str,
    password_hash: str,
    department: str,
    year_of_study: int,
    contact_number: str = "",
    account_status: str = "Active",
) -> int:
    return db.execute(
        """
        INSERT INTO students
            (student_code, full_name, email, password_hash, department,
             year_of_study, contact_number, account_status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            student_code.strip().upper(),
            full_name.strip(),
            email.strip().lower(),
            password_hash,
            department.strip(),
            int(year_of_study),
            (contact_number or "").strip() or None,
            account_status if account_status in ("Active", "Inactive") else "Active",
        ),
        return_lastrowid=True,
    )


def update_student(
    student_id: int,
    student_code: str,
    full_name: str,
    email: str,
    department: str,
    year_of_study: int,
    contact_number: str,
    account_status: str,
):
    db.execute(
        """
        UPDATE students
        SET student_code = %s,
            full_name = %s,
            email = %s,
            department = %s,
            year_of_study = %s,
            contact_number = %s,
            account_status = %s
        WHERE id = %s
        """,
        (
            student_code.strip().upper(),
            full_name.strip(),
            email.strip().lower(),
            department.strip(),
            int(year_of_study),
            (contact_number or "").strip() or None,
            account_status if account_status in ("Active", "Inactive") else "Active",
            student_id,
        ),
    )


def update_student_profile_limited(student_id: int, full_name: str, contact_number: str):
    """Fields students are permitted to update themselves."""
    db.execute(
        """
        UPDATE students
        SET full_name = %s, contact_number = %s
        WHERE id = %s
        """,
        (full_name.strip(), (contact_number or "").strip() or None, student_id),
    )


def update_student_password(student_id: int, password_hash: str):
    db.execute(
        "UPDATE students SET password_hash = %s WHERE id = %s",
        (password_hash, student_id),
    )


def update_student_status(student_id: int, account_status: str):
    db.execute(
        "UPDATE students SET account_status = %s WHERE id = %s",
        (account_status if account_status in ("Active", "Inactive") else "Inactive", student_id),
    )


def update_student_login(student_id: int):
    db.execute("UPDATE students SET last_login = NOW() WHERE id = %s", (student_id,))


def delete_student(student_id: int):
    db.execute("DELETE FROM students WHERE id = %s", (student_id,))


def list_departments():
    rows = db.fetch_all("SELECT DISTINCT department FROM students ORDER BY department ASC")
    return [r["department"] for r in rows if r.get("department")]


def list_students(search: str = "", department: str = "", status: str = ""):
    where = ["1=1"]
    params = []
    if search:
        like = f"%{search.strip()}%"
        where.append("(s.full_name LIKE %s OR s.student_code LIKE %s OR s.email LIKE %s)")
        params.extend([like, like, like])
    if department:
        where.append("s.department = %s")
        params.append(department)
    if status in ("Active", "Inactive"):
        where.append("s.account_status = %s")
        params.append(status)

    today = date.today().isoformat()
    query = f"""
        SELECT
            s.id, s.student_code, s.full_name, s.email, s.department,
            s.year_of_study, s.contact_number, s.account_status, s.last_login, s.created_at,
            COUNT(stp.progress_id) AS total_tasks,
            SUM(CASE WHEN stp.status = 'Completed' THEN 1 ELSE 0 END) AS completed_tasks,
            SUM(CASE WHEN stp.status = 'Pending' THEN 1 ELSE 0 END) AS pending_tasks,
            SUM(CASE WHEN stp.status = 'In Progress' THEN 1 ELSE 0 END) AS in_progress_tasks,
            SUM(CASE WHEN stp.status != 'Completed' AND t.deadline < %s THEN 1 ELSE 0 END) AS overdue_tasks,
            COALESCE(AVG(stp.progress_percent), 0) AS avg_progress_percent
        FROM students s
        LEFT JOIN student_task_progress stp ON stp.student_id = s.id
        LEFT JOIN tasks t ON t.task_id = stp.task_id
        WHERE {' AND '.join(where)}
        GROUP BY s.id
        ORDER BY s.full_name ASC
    """
    rows = db.fetch_all(query, tuple([today] + params))
    for r in rows:
        total = int(r["total_tasks"] or 0)
        done = int(r["completed_tasks"] or 0)
        r["total_tasks"] = total
        r["completed_tasks"] = done
        r["pending_tasks"] = int(r["pending_tasks"] or 0)
        r["in_progress_tasks"] = int(r["in_progress_tasks"] or 0)
        r["overdue_tasks"] = int(r["overdue_tasks"] or 0)
        r["avg_progress_percent"] = round(float(r["avg_progress_percent"] or 0), 1)
        r["completion_pct"] = round((done / total) * 100, 1) if total > 0 else 0.0
    return rows


def get_student_progress_summary(student_id: int, late_counts_as_attended: bool = True):
    today = date.today().isoformat()
    task_row = db.fetch_one(
        """
        SELECT
            COUNT(stp.progress_id) AS total_tasks,
            SUM(CASE WHEN stp.status = 'Completed' THEN 1 ELSE 0 END) AS completed_tasks,
            SUM(CASE WHEN stp.status = 'Pending' THEN 1 ELSE 0 END) AS pending_tasks,
            SUM(CASE WHEN stp.status = 'In Progress' THEN 1 ELSE 0 END) AS in_progress_tasks,
            SUM(CASE WHEN stp.status != 'Completed' AND t.deadline < %s THEN 1 ELSE 0 END) AS overdue_tasks,
            COALESCE(AVG(stp.progress_percent), 0) AS avg_progress_percent
        FROM student_task_progress stp
        JOIN tasks t ON t.task_id = stp.task_id
        WHERE stp.student_id = %s
        """,
        (today, student_id),
    ) or {}

    att_row = db.fetch_one(
        """
        SELECT
            COUNT(*) AS total_days,
            SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) AS present_days,
            SUM(CASE WHEN status = 'Late' THEN 1 ELSE 0 END) AS late_days,
            SUM(CASE WHEN status = 'Absent' THEN 1 ELSE 0 END) AS absent_days
        FROM attendance
        WHERE student_id = %s
        """,
        (student_id,),
    ) or {}

    total_tasks = int(task_row.get("total_tasks") or 0)
    completed = int(task_row.get("completed_tasks") or 0)
    pending = int(task_row.get("pending_tasks") or 0)
    in_progress = int(task_row.get("in_progress_tasks") or 0)
    overdue = int(task_row.get("overdue_tasks") or 0)
    completion_pct = round((completed / total_tasks) * 100, 1) if total_tasks > 0 else 0.0

    total_days = int(att_row.get("total_days") or 0)
    present_days = int(att_row.get("present_days") or 0)
    late_days = int(att_row.get("late_days") or 0)
    absent_days = int(att_row.get("absent_days") or 0)
    attended = present_days + (late_days if late_counts_as_attended else 0)
    att_pct = round((attended / total_days) * 100, 1) if total_days > 0 else 0.0

    return {
        "total_tasks": total_tasks,
        "completed_tasks": completed,
        "pending_tasks": pending,
        "in_progress_tasks": in_progress,
        "incomplete_tasks": pending + in_progress,
        "overdue_tasks": overdue,
        "avg_progress_percent": round(float(task_row.get("avg_progress_percent") or 0), 1),
        "completion_pct": completion_pct,
        "total_days": total_days,
        "present_days": present_days,
        "late_days": late_days,
        "absent_days": absent_days,
        "attendance_pct": att_pct,
    }


def get_leaderboard(department: str = ""):
    """
    Fair dynamic leaderboard ranking based on actual task completion records.
    Only active students are ranked. Ties in (completion_pct, completed_tasks, overdue_tasks)
    share the same competition rank; students with 0 assigned tasks appear unranked at the bottom.
    """
    today = date.today().isoformat()
    where = ["s.account_status = 'Active'"]
    params = [today]
    if department:
        where.append("s.department = %s")
        params.append(department)

    rows = db.fetch_all(
        f"""
        SELECT
            s.id, s.student_code, s.full_name, s.department, s.year_of_study,
            COUNT(stp.progress_id) AS total_tasks,
            SUM(CASE WHEN stp.status = 'Completed' THEN 1 ELSE 0 END) AS completed_tasks,
            SUM(CASE WHEN stp.status != 'Completed' AND t.deadline < %s THEN 1 ELSE 0 END) AS overdue_tasks,
            COALESCE(AVG(stp.progress_percent), 0) AS avg_progress_percent
        FROM students s
        LEFT JOIN student_task_progress stp ON stp.student_id = s.id
        LEFT JOIN tasks t ON t.task_id = stp.task_id
        WHERE {' AND '.join(where)}
        GROUP BY s.id
        """,
        tuple(params),
    )

    for r in rows:
        total = int(r["total_tasks"] or 0)
        done = int(r["completed_tasks"] or 0)
        r["total_tasks"] = total
        r["completed_tasks"] = done
        r["overdue_tasks"] = int(r["overdue_tasks"] or 0)
        r["avg_progress_percent"] = round(float(r["avg_progress_percent"] or 0), 1)
        r["completion_pct"] = round((done / total) * 100, 1) if total > 0 else 0.0

    # Sort: students with assigned tasks first, ranked fairly
    rows.sort(
        key=lambda x: (
            0 if x["total_tasks"] > 0 else 1,
            -x["completion_pct"],
            -x["completed_tasks"],
            x["overdue_tasks"],
            -x["avg_progress_percent"],
            x["full_name"].lower(),
        )
    )

    prev_key = None
    rank = 0
    for idx, r in enumerate(rows, start=1):
        if r["total_tasks"] == 0:
            r["rank"] = None
            continue
        key = (r["completion_pct"], r["completed_tasks"], r["overdue_tasks"])
        if key != prev_key:
            rank = idx
            prev_key = key
        r["rank"] = rank

    return rows
