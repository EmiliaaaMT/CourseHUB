"""聚合选课规则，供课程列表、模拟及正式选课复用。"""
from .conflict_service import check_conflict
from .credit_service import check_credits, term_limits
from .prerequisite_service import check_prerequisites, GraduationError, guard_drop, passed, related

REQUIRED = ("通识必修", "学科基础", "专业必修")


def evaluate(db, student, target, selected):
    """返回界面短状态和详细原因。"""
    if target.status not in ("开放", "已开放", "open"):
        return "未开放", "教学班未开放"
    row = db.execute(
        """
        SELECT s.major, tp.major AS plan_major
        FROM students s
        LEFT JOIN training_plans tp ON tp.plan_id = s.plan_id
        WHERE s.student_id = ?
        """,
        (student,),
    ).fetchone()
    if not row:
        return "不可选", "学生不存在"
    allowed_major = row["plan_major"] or "地理信息科学"
    if target.course.category not in ("通识选修", "个性课程") and row["major"] != allowed_major:
        return "专业限制", f"仅限{allowed_major}专业"
    ok, reason = check_prerequisites(db, student, target, selected)
    if not ok:
        return ("已修完" if reason == "课程已修完" else "缺少先修"), reason
    conflict, reason = check_conflict(selected, target)
    if conflict:
        return "时间冲突", reason
    _, maximum = term_limits(db, target.semester_id)
    ok, reason = check_credits(selected, target.course, maximum)
    if not ok:
        return "学分超限", reason
    return "可选", ""
