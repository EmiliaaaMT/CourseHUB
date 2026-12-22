"""每周固定时段的冲突判定。星期从 0 起，起止节次均包含在内。"""
from itertools import combinations

from models.teaching_class import WEEKDAYS


def overlaps(left, right):
    return left[0] == right[0] and max(left[1], right[1]) <= min(left[2], right[2])


def check_conflict(selected_classes, new_class):
    """检查所有上课时段，返回 (是否冲突, 原因)。"""
    slots = new_class.get_slots_tuples()
    for other in selected_classes:
        if other.semester_id != new_class.semester_id:
            continue
        for old in other.get_slots_tuples():
            for new in slots:
                if overlaps(old, new):
                    name = other.course.course_name if other.course else other.course_id
                    period = max(old[1], new[1])
                    return True, f"与《{name}》时间冲突（{WEEKDAYS[old[0]]}第{period}节）"
    return False, ""


def check_teaching_slots(db, teacher_id, term, slots, editing=None):
    """检查班内、教师、教室及调课时已选学生的占用情况。"""
    times = [(int(day), int(a), int(b), str(room).strip()) for day, a, b, room, *_ in slots]
    if any(overlaps(a, b) for a, b in combinations(times, 2)):
        return "同一教学班的上课时段重叠"
    occupied = db.execute("""
        SELECT s.weekday, s.start_period, s.end_period, s.classroom,
               t.teacher_id, t.class_id, c.course_name
        FROM schedules s JOIN teaching_classes t USING(class_id)
        JOIN courses c USING(course_id)
        WHERE t.semester_id=? AND t.class_id IS NOT ?
    """, (term, editing))
    peers = set()
    if editing:
        peers = {r[0] for r in db.execute("""
            SELECT b.class_id FROM enrollments a JOIN enrollments b
              ON a.student_id=b.student_id AND a.mode=b.mode AND a.semester_id=b.semester_id
            WHERE a.class_id=? AND a.status='selected' AND b.status='selected'
        """, (editing,))}
    for row in occupied:
        for slot in times:
            if not overlaps(slot, row):
                continue
            if row["teacher_id"] == teacher_id:
                reason = "教师授课时间冲突"
            elif row["classroom"].strip().casefold() == slot[3].casefold():
                reason = f"教室 {slot[3]} 已占用"
            elif row["class_id"] in peers:
                reason = "已选学生的课表冲突"
            else:
                continue
            return f"{reason}（{row['course_name']}，{WEEKDAYS[slot[0]]}第{max(slot[1],row[1])}节）"
    return ""
