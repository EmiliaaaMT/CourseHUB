"""以课程编号去重，分别计算学期选课学分和已通过课程的毕业进度。"""
from decimal import Decimal

from config import CATEGORY_MIN_CREDITS, GRADUATION_MIN_CREDITS, MAX_TERM_CREDITS, MIN_TERM_CREDITS, NO_MINIMUM_TERMS
from models.course import normalize_category


def calculate_credits(courses):
    """接受课程对象或附带课程的教学班。同编号重修只计一次。"""
    unique = {}
    for item in courses:
        course = getattr(item, "course", item)
        unique[course.course_id] = Decimal(str(course.credits))
    return float(sum(unique.values()))


def check_credits(selected_courses, new_course, maximum=MAX_TERM_CREDITS):
    total = calculate_credits([*selected_courses, new_course])
    if total > maximum:
        return False, f"选课后共 {total:g} 学分，超过学期上限 {maximum:g} 学分"
    return True, ""


def term_limits(db, term):
    row = db.execute("SELECT min_credits, max_credits FROM semesters WHERE semester_id=?", (term,)).fetchone()
    if not row:
        raise ValueError("学期不存在")
    minimum = 0 if int(term) in NO_MINIMUM_TERMS else max(MIN_TERM_CREDITS, row[0])
    return minimum, min(MAX_TERM_CREDITS, row[1])


def graduation(db, student, before_term=None):
    required = {r[0] for r in db.execute("""
        SELECT p.course_id FROM plan_courses p JOIN students s USING(plan_id)
        WHERE s.student_id=? AND p.is_required=1
    """, (student,))}
    earned = dict.fromkeys(CATEGORY_MIN_CREDITS, Decimal(0))
    # EXISTS 只按课程计一次，不能把未通过、在修、预选计入毕业学分。
    for code, category, credits in db.execute("""
        SELECT course_id, category, credits FROM courses c
        WHERE EXISTS (SELECT 1 FROM academic_records a WHERE a.student_id=?
                      AND a.passed=1 AND a.course_id=c.course_id
                      AND (? IS NULL OR a.semester_id < ?))
    """, (student, before_term, before_term)):
        required.discard(code)
        category = normalize_category(category)
        if category in earned:
            earned[category] += Decimal(str(credits))
    total = float(sum(earned.values()))
    remaining = {k: float(max(0, Decimal(str(limit)) - earned[k]))
                 for k, limit in CATEGORY_MIN_CREDITS.items()}
    return {
        "eligible": not required and not any(remaining.values()) and total >= GRADUATION_MIN_CREDITS,
        "total": total,
        "earned": {k: float(v) for k, v in earned.items()},
        "remaining": remaining,
        "missing": sorted(required),
    }
