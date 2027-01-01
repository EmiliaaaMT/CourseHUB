"""课程、培养方案和教学班查询服务。"""
from database.connection import get_connection
from models.course import Course
from models.teaching_class import ScheduleSlot, TeachingClass


def load_prerequisites_map(conn):
    """读取全部课程的先修课程名称映射：{课程编号: [先修课名1, 先修课名2]}。"""
    rows = conn.execute(
        """
        SELECT p.course_id, c.course_name, a.course_id IS NOT NULL AS concurrent
        FROM prerequisites p
        JOIN courses c ON c.course_id = p.prerequisite_id
        LEFT JOIN concurrent_allowed a ON a.course_id=p.course_id AND a.prerequisite_id=p.prerequisite_id
        ORDER BY p.course_id, c.course_name
        """
    ).fetchall()
    result = {}
    for row in rows:
        cid = row["course_id"]
        if cid not in result:
            result[cid] = []
        result[cid].append(row["course_name"] + ("（可同修）" if row["concurrent"] else ""))
    return result


def build_course(row, prereq_map):
    """把数据库 courses 表的一行转成 Course 对象。"""
    cid = row["course_id"]
    return Course(
        course_id=cid,
        course_name=row["course_name"],
        category=row["category"],
        credits=row["credits"],
        recommended_semester=row["recommended_semester"],
        english_name=row["english_name"],
        department=row["department"],
        total_hours=row["total_hours"],
        theory_hours=row["theory_hours"],
        experiment_hours=row["experiment_hours"],
        computer_hours=row["computer_hours"],
        practice_hours=row["practice_hours"],
        min_semester=row["min_semester"],
        assessment_type=row["assessment_type"],
        description=row["description"],
        prerequisites=prereq_map.get(cid, []),
    )


def count_formal_enrolled(conn, class_id):
    """统计某个教学班当前的正式已选人数。"""
    row = conn.execute(
        """
        SELECT COUNT(*) AS cnt FROM enrollments
        WHERE class_id = ? AND mode = 'formal' AND status = 'selected'
        """,
        (class_id,),
    ).fetchone()
    return int(row["cnt"])


def load_classes(conn, prereq_map, *, semester_id=None, category=None, weekday=None,
                 keyword=None, credits=None, class_id=None, student_id=None, mode=None):
    """课程列表与事务内选课共用同一查询，选课列表保持原选入顺序。"""
    sql = """
        SELECT tc.*, u.name AS teacher_name,
               (SELECT count(*) FROM enrollments e WHERE e.class_id=tc.class_id
                AND e.mode='formal' AND e.status='selected') AS enrolled_count,
               c.course_name, c.english_name, c.category, c.department,
               c.credits, c.total_hours, c.theory_hours, c.experiment_hours,
               c.computer_hours, c.practice_hours, c.recommended_semester,
               c.min_semester, c.assessment_type, c.description
        FROM teaching_classes tc
        JOIN courses c ON c.course_id = tc.course_id
        JOIN teachers t ON t.teacher_id = tc.teacher_id
        JOIN users u ON u.user_id = t.user_id
    """
    params = []
    if student_id is not None:
        sql += """ JOIN enrollments picked ON picked.class_id=tc.class_id
                   AND picked.student_id=? AND picked.mode=? AND picked.status='selected' """
        params.extend((student_id, mode))
    sql += " WHERE 1 = 1"
    if class_id is not None:
        sql += " AND tc.class_id = ?"
        params.append(class_id)
    if semester_id is not None:
        sql += " AND tc.semester_id = ?"
        params.append(int(semester_id))
    if category and category != "全部类别":
        sql += " AND c.category = ?"
        params.append(category)
    if keyword and str(keyword).strip():
        like_kw = "%" + str(keyword).strip() + "%"
        sql += " AND (c.course_name LIKE ? OR c.course_id LIKE ? OR u.name LIKE ?)"
        params.append(like_kw)
        params.append(like_kw)
        params.append(like_kw)

    if credits is not None:
        sql += " AND c.credits = ?"
        params.append(float(credits))
    if student_id is None:
        sql += " ORDER BY tc.semester_id, tc.course_id, tc.class_number"
    else:
        sql += " ORDER BY tc.semester_id, picked.enrollment_id"
    rows = conn.execute(sql, params).fetchall()

    # 批量读取课表，避免八学期列表对每个班单独查询时段和名额。
    slots_by_id = {row["class_id"]: [] for row in rows}
    ids = list(slots_by_id)
    for i in range(0, len(ids), 900):
        batch = ids[i:i+900]
        marks = ",".join("?" for _ in batch)
        for slot in conn.execute(f"""SELECT * FROM schedules WHERE class_id IN ({marks})
                ORDER BY class_id, weekday, start_period, end_period""", batch):
            slots_by_id[slot["class_id"]].append(ScheduleSlot(**dict(slot)))

    classes = []
    for row in rows:
        slots = slots_by_id[row["class_id"]]
        if weekday is not None and not any(slot.weekday == int(weekday) for slot in slots):
            continue
        course = build_course(row, prereq_map)
        tc = TeachingClass(
            class_id=row["class_id"],
            course_id=row["course_id"],
            teacher_id=row["teacher_id"],
            semester_id=row["semester_id"],
            class_number=row["class_number"],
            class_name=row["class_name"],
            teacher_name=row["teacher_name"],
            capacity=row["capacity"],
            enrolled_count=row["enrolled_count"],
            target_major=row["target_major"],
            target_grade=row["target_grade"],
            status=row["status"],
            schedule_slots=slots,
            course=course,
        )
        classes.append(tc)
    return classes


class CourseService:
    """课程与教学班查询服务。"""

    def __init__(self, db_path=None):
        self.db_path = db_path

    def get_all_courses(self, category=None, semester_id=None, keyword=None):
        """查询课程列表，支持按类别、建议学期和关键词筛选。"""
        conn = get_connection(self.db_path)
        try:
            prereq_map = load_prerequisites_map(conn)
            sql = "SELECT * FROM courses WHERE 1 = 1"
            params = []

            if category and category != "全部类别":
                sql += " AND category = ?"
                params.append(category)
            if semester_id:
                sql += " AND recommended_semester = ?"
                params.append(int(semester_id))
            if keyword and str(keyword).strip():
                like_kw = "%" + str(keyword).strip() + "%"
                sql += " AND (course_name LIKE ? OR course_id LIKE ?)"
                params.append(like_kw)
                params.append(like_kw)

            sql += " ORDER BY recommended_semester, course_id"
            rows = conn.execute(sql, params).fetchall()
            courses = []
            for row in rows:
                courses.append(build_course(row, prereq_map))
            return courses
        finally:
            conn.close()

    def get_course_by_id(self, course_id):
        """按课程编号查询单门课程。"""
        conn = get_connection(self.db_path)
        try:
            row = conn.execute("SELECT * FROM courses WHERE course_id = ?", (course_id,)).fetchone()
            if not row:
                return None
            prereq_map = load_prerequisites_map(conn)
            return build_course(row, prereq_map)
        finally:
            conn.close()

    def get_prerequisites(self, course_id):
        """返回某门课程的先修课程列表（包含课程编号和名称）。"""
        conn = get_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT c.course_id, c.course_name
                FROM prerequisites p
                JOIN courses c ON c.course_id = p.prerequisite_id
                WHERE p.course_id = ?
                ORDER BY c.course_id
                """,
                (course_id,),
            ).fetchall()
            result = []
            for row in rows:
                result.append({"course_id": row["course_id"], "course_name": row["course_name"]})
            return result
        finally:
            conn.close()

    def get_courses(self, semester_id=None, category=None, weekday=None, keyword=None, credits=None, *, class_id=None):
        """查询指定学期的教学班列表（含课程信息、教师姓名、时段、正式已选人数）。"""
        conn = get_connection(self.db_path)
        try:
            prereq_map = load_prerequisites_map(conn)
            return load_classes(conn, prereq_map, semester_id=semester_id, category=category,
                                weekday=weekday, keyword=keyword, credits=credits, class_id=class_id)
        finally:
            conn.close()

    def get_teaching_class_by_id(self, class_id):
        """按教学班编号查询单个教学班对象。"""
        rows = self.get_courses(class_id=class_id)
        return rows[0] if rows else None


def get_courses(semester_id=None, db_path=None):
    """便捷函数，与 AGENTS.md 7.3 接口示例保持一致。"""
    service = CourseService(db_path)
    return service.get_courses(semester_id=semester_id)
