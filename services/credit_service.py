"""学分统计与限制检查模块（按课程编号去重，避免重复统计）。"""
from decimal import Decimal
import math

from config import (
    CATEGORY_MIN_CREDITS,
    GRADUATION_MIN_CREDITS,
    MAX_TERM_CREDITS,
    MIN_TERM_CREDITS,
    NO_MINIMUM_TERMS,
)
from models.course import normalize_category


def calculate_credits(courses):
    """计算一组课程或教学班的总学分，同课程编号只计一次。"""
    credit_by_course = {}
    for item in courses:
        # 兼容教学班对象（有 course 属性）和课程对象两种输入
        if hasattr(item, "course") and item.course is not None:
            course = item.course
        else:
            course = item
        credit_by_course[course.course_id] = Decimal(str(course.credits))

    total = Decimal("0")
    for credit_value in credit_by_course.values():
        total += credit_value
    return float(total)


def check_credits(selected_courses, new_course, maximum=MAX_TERM_CREDITS):
    """检查加入新课程后是否超过学期最高学分限制。"""
    all_courses = list(selected_courses) + [new_course]
    total = calculate_credits(all_courses)
    if total > maximum:
        return False, f"选课后共 {total:g} 学分，超过学期上限 {maximum:g} 学分"
    return True, ""


def _read_rule_number(db, rule_key, default_value):
    """从 system_rules 表读取数值型规则；未配置或格式无效时返回默认值。"""
    row = db.execute(
        "SELECT rule_value FROM system_rules WHERE rule_key = ?",
        (rule_key,),
    ).fetchone()
    if not row:
        return default_value
    try:
        value = float(row[0])
    except (TypeError, ValueError):
        return default_value
    if not math.isfinite(value):
        return default_value
    return value


def term_limits(db, semester_id):
    """返回指定学期的 (最低学分, 最高学分)，优先使用 system_rules 中的配置。"""
    row = db.execute(
        "SELECT min_credits, max_credits FROM semesters WHERE semester_id = ?",
        (semester_id,),
    ).fetchone()
    if not row:
        raise ValueError("学期不存在")

    rule_min = _read_rule_number(db, "min_credits_per_semester", float(row[0]))
    rule_max = _read_rule_number(db, "max_credits_per_semester", float(row[1]))

    # 第 7、8 学期不设最低学分限制
    if int(semester_id) in NO_MINIMUM_TERMS:
        minimum = 0.0
    else:
        minimum = max(0.0, rule_min)

    maximum = rule_max if rule_max > 0 else float(row[1])
    if maximum < minimum:
        maximum = minimum
    return minimum, maximum


def graduation(db, student_id, before_term=None):
    """统计学生已通过课程的分类学分与毕业审核结果。"""
    required_rows = db.execute(
        """
        SELECT p.course_id FROM plan_courses p
        JOIN students s ON s.plan_id = p.plan_id
        WHERE s.student_id = ? AND p.is_required = 1
        """,
        (student_id,),
    ).fetchall()
    missing_required = set()
    for row in required_rows:
        missing_required.add(row[0])

    earned = {}
    for category_name in CATEGORY_MIN_CREDITS:
        earned[category_name] = Decimal("0")

    # 使用 EXISTS 确保同一门课即使有多条记录也只计一次
    passed_rows = db.execute(
        """
        SELECT c.course_id, c.category, c.credits FROM courses c
        WHERE EXISTS (
            SELECT 1 FROM academic_records a
            WHERE a.student_id = ?
              AND a.passed = 1
              AND a.course_id = c.course_id
              AND (? IS NULL OR a.semester_id < ?)
        )
        """,
        (student_id, before_term, before_term),
    ).fetchall()

    for course_id, category, credits in passed_rows:
        missing_required.discard(course_id)
        norm_cat = normalize_category(category)
        if norm_cat in earned:
            earned[norm_cat] += Decimal(str(credits))

    total = float(sum(earned.values()))
    earned_float = {}
    remaining = {}
    for category_name, min_required in CATEGORY_MIN_CREDITS.items():
        earned_val = earned[category_name]
        earned_float[category_name] = float(earned_val)
        diff = Decimal(str(min_required)) - earned_val
        remaining[category_name] = float(diff) if diff > 0 else 0.0

    min_total = _read_rule_number(db, "graduation_min_credits", GRADUATION_MIN_CREDITS)
    all_categories_ok = all(value == 0 for value in remaining.values())
    eligible = (not missing_required) and all_categories_ok and (total >= min_total)

    return {
        "eligible": eligible,
        "total": total,
        "required_total": float(min_total),
        "earned": earned_float,
        "remaining": remaining,
        "missing": sorted(missing_required),
    }
