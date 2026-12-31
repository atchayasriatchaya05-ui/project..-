from datetime import date
import db


def mark_attendance_single(student_id: int, att_date: str, status: str, remarks: str, admin_id: int):
    """
    Insert attendance for (student_id, attendance_date).
    Raises duplicate error if record already exists (enforced by UNIQUE constraint + check).
    """
    if status not in ("Present", "Absent", "Late"):
        return False, "Invalid attendance status."
    existing = db.fetch_one(
        "SELECT attendance_id FROM attendance WHERE student_id = %s AND attendance_date = %s",
        (student_id, att_date),
    )
    if existing:
        return False, "Attendance for this student on that date already exists. Use Edit instead."
    db.execute(
        """
        INSERT INTO attendance (student_id, attendance_date, status, remarks, marked_by)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (student_id, att_date, status, (remarks or "").strip() or None, admin_id),
    )
    return True, "Attendance recorded."


def update_attendance_record(attendance_id: int, status: str, remarks: str, admin_id: int):
    if status not in ("Present", "Absent", "Late"):
        return False, "Invalid attendance status."
    db.execute(
        """
        UPDATE attendance
        SET status = %s, remarks = %s, marked_by = %s
        WHERE attendance_id = %s
        """,
        (status, (remarks or "").strip() or None, admin_id, attendance_id),
    )
    return True, "Attendance record updated."


def mark_attendance_bulk(att_date: str, entries: list, admin_id: int):
    """
    Upsert daily attendance entries safely using UNIQUE(student_id, attendance_date).
    Each entry is (student_id, status, remarks). Never creates duplicate rows.
    """
    saved = 0
    for student_id, status, remarks in entries:
        if status not in ("Present", "Absent", "Late"):
            continue
        db.execute(
            """
            INSERT INTO attendance (student_id, attendance_date, status, remarks, marked_by)
            VALUES (%s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                status = VALUES(status),
                remarks = VALUES(remarks),
                marked_by = VALUES(marked_by)
            """,
            (int(student_id), att_date, status, (remarks or "").strip() or None, admin_id),
        )
        saved += 1
    return saved


def get_daily_attendance(att_date: str, search: str = "", department: str = ""):
    where = ["s.account_status = 'Active'"]
    params = [att_date]
    if search:
        like = f"%{search.strip()}%"
        where.append("(s.full_name LIKE %s OR s.student_code LIKE %s)")
        params.extend([like, like])
    if department:
        where.append("s.department = %s")
        params.append(department)

    return db.fetch_all(
        f"""
        SELECT
            s.id AS student_id, s.student_code, s.full_name, s.department, s.year_of_study,
            a.attendance_id, a.status, a.remarks, a.updated_at
        FROM students s
        LEFT JOIN attendance a
            ON a.student_id = s.id AND a.attendance_date = %s
        WHERE {' AND '.join(where)}
        ORDER BY s.full_name ASC
        """,
        tuple(params),
    )


def get_monthly_attendance_summary(year_month: str, search: str = "", department: str = "", late_counts_as_attended: bool = True):
    where = ["1=1"]
    params = [year_month]
    if search:
        like = f"%{search.strip()}%"
        where.append("(s.full_name LIKE %s OR s.student_code LIKE %s)")
        params.extend([like, like])
    if department:
        where.append("s.department = %s")
        params.append(department)

    rows = db.fetch_all(
        f"""
        SELECT
            s.id AS student_id, s.student_code, s.full_name, s.department, s.account_status,
            COUNT(a.attendance_id) AS total_days,
            SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present_days,
            SUM(CASE WHEN a.status = 'Late' THEN 1 ELSE 0 END) AS late_days,
            SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent_days
        FROM students s
        LEFT JOIN attendance a
            ON a.student_id = s.id AND DATE_FORMAT(a.attendance_date, '%Y-%m') = %s
        WHERE {' AND '.join(where)}
        GROUP BY s.id
        ORDER BY s.full_name ASC
        """,
        tuple(params),
    )
    for r in rows:
        total = int(r["total_days"] or 0)
        present = int(r["present_days"] or 0)
        late = int(r["late_days"] or 0)
        absent = int(r["absent_days"] or 0)
        attended = present + (late if late_counts_as_attended else 0)
        r["total_days"] = total
        r["present_days"] = present
        r["late_days"] = late
        r["absent_days"] = absent
        r["attendance_pct"] = round((attended / total) * 100, 1) if total > 0 else 0.0
    return rows


def get_student_attendance_history(student_id: int, year_month: str = "", late_counts_as_attended: bool = True):
    where = ["student_id = %s"]
    params = [student_id]
    if year_month:
        where.append("DATE_FORMAT(attendance_date, '%Y-%m') = %s")
        params.append(year_month)

    records = db.fetch_all(
        f"""
        SELECT attendance_id, attendance_date, status, remarks, updated_at
        FROM attendance
        WHERE {' AND '.join(where)}
        ORDER BY attendance_date DESC
        """,
        tuple(params),
    )
    monthly = db.fetch_all(
        """
        SELECT
            DATE_FORMAT(attendance_date, '%Y-%m') AS ym,
            COUNT(*) AS total_days,
            SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) AS present_days,
            SUM(CASE WHEN status = 'Late' THEN 1 ELSE 0 END) AS late_days,
            SUM(CASE WHEN status = 'Absent' THEN 1 ELSE 0 END) AS absent_days
        FROM attendance
        WHERE student_id = %s
        GROUP BY DATE_FORMAT(attendance_date, '%Y-%m')
        ORDER BY ym DESC
        """,
        (student_id,),
    )
    for m in monthly:
        total = int(m["total_days"] or 0)
        present = int(m["present_days"] or 0)
        late = int(m["late_days"] or 0)
        absent = int(m["absent_days"] or 0)
        attended = present + (late if late_counts_as_attended else 0)
        m["total_days"] = total
        m["present_days"] = present
        m["late_days"] = late
        m["absent_days"] = absent
        m["attendance_pct"] = round((attended / total) * 100, 1) if total > 0 else 0.0

    # Summary across filtered records
    total_f = len(records)
    pres_f = sum(1 for r in records if r["status"] == "Present")
    late_f = sum(1 for r in records if r["status"] == "Late")
    abs_f = sum(1 for r in records if r["status"] == "Absent")
    att_f = pres_f + (late_f if late_counts_as_attended else 0)
    pct_f = round((att_f / total_f) * 100, 1) if total_f > 0 else 0.0

    return {
        "records": records,
        "monthly": monthly,
        "summary": {
            "total_days": total_f,
            "present_days": pres_f,
            "late_days": late_f,
            "absent_days": abs_f,
            "attendance_pct": pct_f,
        },
    }


def get_attendance_report_rows(date_from: str = "", date_to: str = "", department: str = ""):
    where = ["1=1"]
    params = []
    if date_from:
        where.append("a.attendance_date >= %s")
        params.append(date_from)
    if date_to:
        where.append("a.attendance_date <= %s")
        params.append(date_to)
    if department:
        where.append("s.department = %s")
        params.append(department)

    return db.fetch_all(
        f"""
        SELECT a.attendance_date, s.student_code, s.full_name, s.department,
               a.status, a.remarks
        FROM attendance a
        JOIN students s ON s.id = a.student_id
        WHERE {' AND '.join(where)}
        ORDER BY a.attendance_date DESC, s.full_name ASC
        """,
        tuple(params),
    )


def today_iso() -> str:
    return date.today().isoformat()
