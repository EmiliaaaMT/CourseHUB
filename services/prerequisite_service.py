"""课程先修关系检查模块（只保存直接依赖，间接关系使用普通循环逐层查找）。"""


class GraduationError(ValueError):
    """退选将破坏同修要求或无法在第八学期前完成必修课时抛出。"""


def related(db, course_id, reverse=False, direct=False):
    """查询某门课程的先修课程（reverse=False）或后修课程（reverse=True）。

    参数 direct=True 时只查直接相连的一层；否则用队列逐层查找全部间接关系。
    """
    if reverse:
        query_sql = "SELECT course_id FROM prerequisites WHERE prerequisite_id = ?"
    else:
        query_sql = "SELECT prerequisite_id FROM prerequisites WHERE course_id = ?"

    rows = db.execute(query_sql, (course_id,)).fetchall()
    direct_ids = set()
    for row in rows:
        direct_ids.add(row[0])

    if direct:
        return direct_ids

    visited = set()
    queue = list(direct_ids)
    while queue:
        current_id = queue.pop(0)
        if current_id in visited:
            continue
        visited.add(current_id)
        next_rows = db.execute(query_sql, (current_id,)).fetchall()
        for next_row in next_rows:
            next_id = next_row[0]
            if next_id not in visited:
                queue.append(next_id)
    return visited


def passed(db, student_id, before_term=None):
    """返回学生已通过的课程编号集合；传入 before_term 时只统计此前学期。"""
    rows = db.execute(
        """
        SELECT course_id FROM academic_records
        WHERE student_id = ? AND passed = 1
          AND (? IS NULL OR semester_id < ?)
        """,
        (student_id, before_term, before_term),
    ).fetchall()
    result = set()
    for row in rows:
        result.add(row[0])
    return result


def check_prerequisites(db, student_id, target_class, selected_classes):
    """检查目标教学班是否满足先修与重复修读限制，返回 (是否允许, 原因)。"""
    term = target_class.semester_id
    done_before = passed(db, student_id, term)
    done_including_current = passed(db, student_id, term + 1)

    if target_class.course_id in done_including_current:
        return False, "课程已修完"

    selected_course_ids = set()
    for item in selected_classes:
        if item.semester_id == term:
            selected_course_ids.add(item.course_id)

    missing_names = []
    rows = db.execute(
        """
        SELECT p.prerequisite_id, c.course_name, a.course_id IS NOT NULL AS allow_concurrent
        FROM prerequisites p
        JOIN courses c ON c.course_id = p.prerequisite_id
        LEFT JOIN concurrent_allowed a
               ON a.course_id = p.course_id AND a.prerequisite_id = p.prerequisite_id
        WHERE p.course_id = ?
        ORDER BY p.prerequisite_id
        """,
        (target_class.course_id,),
    ).fetchall()

    for prereq_id, prereq_name, allow_concurrent in rows:
        if prereq_id in done_before:
            continue
        if allow_concurrent and (prereq_id in selected_course_ids or prereq_id in done_including_current):
            continue
        label = prereq_name + ("（可同修）" if allow_concurrent else "")
        missing_names.append(label)

    if missing_names:
        return False, "未满足先修课程 " + "、".join(missing_names)
    return True, ""


def guard_drop(db, student_id, course_id, term, mode):
    """退课前检查：是否破坏同修关系，或导致第八学期结束前无法完成必修课。"""
    completed = passed(db, student_id, term + 1)
    if course_id in completed:
        return

    dependent_row = db.execute(
        """
        SELECT 1 FROM enrollments e
        JOIN concurrent_allowed a ON a.course_id = e.course_id
        WHERE e.student_id = ? AND e.semester_id = ? AND e.mode = ?
          AND e.status = 'selected' AND a.prerequisite_id = ?
        """,
        (student_id, term, mode, course_id),
    ).fetchone()
    if dependent_row:
        raise GraduationError("请先退选依赖本课程的同修课程")

    required_rows = db.execute(
        """
        SELECT p.course_id FROM plan_courses p
        JOIN students s ON s.plan_id = p.plan_id
        WHERE s.student_id = ? AND p.is_required = 1
        """,
        (student_id,),
    ).fetchall()
    required_ids = set()
    for row in required_rows:
        required_ids.add(row[0])

    # 只关心本课程以及它后面的必修课程（尚未通过的部分）
    downstream_ids = related(db, course_id, reverse=True)
    needed_ids = ({course_id} | downstream_ids) & required_ids
    needed_ids = needed_ids - completed
    if not needed_ids:
        return

    # 记录每门课程最早可以在第几学期通过（0 表示此前已通过，9 表示无法按期完成）
    earliest_finish = {}
    for done_id in completed:
        earliest_finish[done_id] = 0

    # 当前学期仍在修的其他课程可假设在本学期末通过
    current_rows = db.execute(
        """
        SELECT course_id FROM enrollments
        WHERE student_id = ? AND semester_id = ? AND mode = ?
          AND status = 'selected' AND course_id <> ?
        """,
        (student_id, term, mode, course_id),
    ).fetchall()
    for row in current_rows:
        if row[0] not in earliest_finish:
            earliest_finish[row[0]] = term

    def calc_earliest_term(target_id):
        if target_id in earliest_finish:
            return earliest_finish[target_id]
        # 先标记为 9，防止异常数据造成无限递归
        earliest_finish[target_id] = 9

        concurrent_rows = db.execute(
            "SELECT prerequisite_id FROM concurrent_allowed WHERE course_id = ?",
            (target_id,),
        ).fetchall()
        concurrent_ids = {row[0] for row in concurrent_rows}

        min_after_term = term
        for prereq_id in related(db, target_id, direct=True):
            prereq_term = calc_earliest_term(prereq_id)
            required_before = prereq_term - (1 if prereq_id in concurrent_ids else 0)
            if required_before > min_after_term:
                min_after_term = required_before

        next_open = db.execute(
            """
            SELECT MIN(semester_id) FROM teaching_classes
            WHERE course_id = ? AND semester_id > ?
              AND status IN ('开放', '已开放', 'open')
            """,
            (target_id, min_after_term),
        ).fetchone()[0]
        earliest_finish[target_id] = next_open if next_open is not None else 9
        return earliest_finish[target_id]

    for needed_id in sorted(needed_ids):
        if calc_earliest_term(needed_id) > 8:
            raise GraduationError(
                f"按已公布的教学班，退选后无法在第八学期结束前完成必修课 {needed_id} 及先修链，请先安排后续教学班。"
            )
