"""每周固定上课时段的冲突判定模块（星期 0–6 表示周一至周日，起止节次均包含在内）。"""
from models.teaching_class import WEEKDAYS


def overlaps(left_slot, right_slot):
    """判断两个 (星期, 开始节次, 结束节次, ...) 时段是否重叠。"""
    same_day = left_slot[0] == right_slot[0]
    if not same_day:
        return False
    return max(left_slot[1], right_slot[1]) <= min(left_slot[2], right_slot[2])


def check_conflict(selected_classes, new_class):
    """检查新教学班与已选教学班是否存在时间冲突，返回 (是否冲突, 原因)。"""
    new_slots = new_class.get_slots_tuples()
    for selected_class in selected_classes:
        if selected_class.semester_id != new_class.semester_id:
            continue
        for existing_slot in selected_class.get_slots_tuples():
            for new_slot in new_slots:
                if overlaps(existing_slot, new_slot):
                    course_name = selected_class.course.course_name if selected_class.course else selected_class.course_id
                    overlap_period = max(existing_slot[1], new_slot[1])
                    day_label = WEEKDAYS[existing_slot[0]]
                    return True, f"与《{course_name}》时间冲突（{day_label}第{overlap_period}节）"
    return False, ""


def check_teaching_slots(db, teacher_id, semester_id, slots, editing_class_id=None):
    """检查教师排课或调课时的班内重叠、教师冲突、教室占用及已选学生课表冲突。"""
    normalized_slots = []
    for slot in slots:
        day = int(slot[0])
        start_period = int(slot[1])
        end_period = int(slot[2])
        classroom = str(slot[3]).strip()
        normalized_slots.append((day, start_period, end_period, classroom))

    # 1. 检查同一教学班内部各时段是否相互重叠
    for i in range(len(normalized_slots)):
        for j in range(i + 1, len(normalized_slots)):
            if overlaps(normalized_slots[i], normalized_slots[j]):
                return "同一教学班的上课时段重叠"

    # 2. 查询同学期其他教学班的全部已占时段
    occupied_rows = db.execute(
        """
        SELECT s.weekday, s.start_period, s.end_period, s.classroom,
               t.teacher_id, t.class_id, c.course_name
        FROM schedules s
        JOIN teaching_classes t ON t.class_id = s.class_id
        JOIN courses c ON c.course_id = t.course_id
        WHERE t.semester_id = ? AND t.class_id IS NOT ?
        """,
        (semester_id, editing_class_id),
    ).fetchall()

    # 3. 调课时收集已选学生还同时选了哪些其他教学班
    peer_class_ids = set()
    if editing_class_id:
        peer_rows = db.execute(
            """
            SELECT b.class_id
            FROM enrollments a
            JOIN enrollments b
              ON a.student_id = b.student_id
             AND a.mode = b.mode
             AND a.semester_id = b.semester_id
            WHERE a.class_id = ? AND a.status = 'selected' AND b.status = 'selected'
            """,
            (editing_class_id,),
        ).fetchall()
        for peer_row in peer_rows:
            peer_class_ids.add(peer_row[0])

    # 4. 逐条比对冲突原因
    for row in occupied_rows:
        for slot in normalized_slots:
            if not overlaps(slot, row):
                continue
            if row["teacher_id"] == teacher_id:
                reason = "教师授课时间冲突"
            elif row["classroom"].strip().casefold() == slot[3].casefold():
                reason = f"教室 {slot[3]} 已占用"
            elif row["class_id"] in peer_class_ids:
                reason = "已选学生的课表冲突"
            else:
                continue
            overlap_period = max(slot[1], row["start_period"])
            day_label = WEEKDAYS[slot[0]]
            return f"{reason}（{row['course_name']}，{day_label}第{overlap_period}节）"
    return ""
