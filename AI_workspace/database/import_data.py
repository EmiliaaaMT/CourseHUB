"""从 Excel (.xlsx) 文件导入课程、培养方案、学生、教师和开课计划。

说明：
- 使用 openpyxl 读取第一张工作表；
- 支持常见中文和英文列名；
- 重复导入时自动更新已有记录，不会产生重复数据，也不会清空选课记录；
- 如果 Excel 文件是 0 字节占位文件，会自动跳过并记录提示。
"""
from pathlib import Path
import re

from openpyxl import load_workbook

from models.course import normalize_category
from services.login_service import hash_password
from .connection import get_connection
from .init_db import DEFAULT_PLAN_ID, init_database

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DEFAULT_IMPORT_PASSWORD = "demo"

WEEKDAY_MAP = {
    "0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6,
    "周一": 0, "星期一": 0, "一": 0,
    "周二": 1, "星期二": 1, "二": 1,
    "周三": 2, "星期三": 2, "三": 2,
    "周四": 3, "星期四": 3, "四": 3,
    "周五": 4, "星期五": 4, "五": 4,
    "周六": 5, "星期六": 5, "六": 5,
    "周日": 6, "星期日": 6, "星期天": 6, "周天": 6, "日": 6, "天": 6,
}

# 用于解析例如 "周一 1-2节 教一101" 这种合并写法的文本
SLOT_PATTERN = re.compile(r"(?:星期|周)([一二三四五六日天1-7])\s*(?:第)?\s*(\d{1,2})\s*[-–—~至到]\s*(\d{1,2})\s*节?")


def make_report(source_name):
    """创建一个简单的导入结果字典。"""
    return {
        "source": source_name,
        "inserted": 0,
        "updated": 0,
        "skipped": 0,
        "warnings": [],
        "errors": [],
    }


def clean_text(value):
    """把单元格的值转成干净的字符串。"""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def to_float(value, default=0.0):
    text = clean_text(value)
    if not text:
        return default
    try:
        return float(text)
    except ValueError:
        return default


def to_int(value, default=1):
    """把 '3'、'第3学期'、'大二上' 都转成数字。"""
    text = clean_text(value)
    if not text:
        return default
    term_map = {
        "大一上": 1, "大一下": 2, "大二上": 3, "大二下": 4,
        "大三上": 5, "大三下": 6, "大四上": 7, "大四下": 8,
    }
    for key in term_map:
        if key in text:
            return term_map[key]
    match = re.search(r"\d+", text)
    if match:
        return int(match.group())
    return default


def split_items(value):
    """把逗号/分号/顿号分隔的先修课程拆成列表。"""
    text = clean_text(value)
    if not text or text in ("无", "暂无", "-", "/"):
        return []
    parts = re.split(r"[、,，;；\n]+", text)
    result = []
    for part in parts:
        name = part.strip()
        if name and name not in ("无", "暂无"):
            result.append(name)
    return result


def parse_weekday(value):
    """解析星期为 0~6（0=周一，6=周日）。"""
    text = clean_text(value)
    if text in WEEKDAY_MAP:
        return WEEKDAY_MAP[text]
    if text.isdigit():
        num = int(text)
        if 1 <= num <= 7:
            return num - 1
    raise ValueError("无法识别的星期: " + text)


def parse_schedule_text(text, default_classroom="待定教室"):
    """解析 '周一 1-2节 教一101; 周三 3-4节 教二203' 这种上课时间字符串。"""
    cleaned = clean_text(text)
    if not cleaned:
        return []
    slots = []
    segments = re.split(r"[;；\n]+", cleaned)
    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue
        match = SLOT_PATTERN.search(seg)
        if not match:
            raise ValueError("无法解析上课时间: " + seg)
        day_char, start_str, end_str = match.groups()
        day = parse_weekday("周" + day_char)
        room = seg[match.end():].strip(" ,，@")
        if not room:
            room = default_classroom or "待定教室"
        slots.append((day, int(start_str), int(end_str), room))
    return slots


def read_excel_rows(path):
    """读取 Excel 第一张表，返回 (字典列表, 警告信息)。"""
    if not path.exists():
        return [], "文件不存在: " + str(path)
    if path.stat().st_size == 0:
        return [], "文件为空（尚未填充数据），已跳过: " + path.name

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book.worksheets[0]
        raw_rows = list(sheet.iter_rows(values_only=True))
    finally:
        book.close()

    if not raw_rows:
        return [], "工作表为空，已跳过: " + path.name

    headers = [clean_text(cell) for cell in raw_rows[0]]
    rows = []
    for raw in raw_rows[1:]:
        if not raw:
            continue
        # 跳过整行都是空值的行
        is_empty = True
        for cell in raw:
            if clean_text(cell) != "":
                is_empty = False
                break
        if is_empty:
            continue
        row_dict = {}
        for i in range(len(headers)):
            if headers[i]:
                row_dict[headers[i]] = raw[i] if i < len(raw) else None
        rows.append(row_dict)
    return rows, None


def get_field(row, names, default=""):
    """按候选列名依次查找非空值（支持中英文表头）。"""
    for name in names:
        if name in row and clean_text(row[name]) != "":
            return row[name]
    return default


def find_course_id(conn, token):
    """支持通过课程编号或课程名称查找课程编号。"""
    row = conn.execute(
        "SELECT course_id FROM courses WHERE course_id = ? OR course_name = ? LIMIT 1",
        (token, token),
    ).fetchone()
    if row:
        return row["course_id"]
    return None


def clamp_semester(value):
    """保证学期编号在 1~8 之间。"""
    num = to_int(value, 1)
    if num < 1:
        return 1
    if num > 8:
        return 8
    return num


def import_courses(path, db_path=None):
    """导入课程表 courses.xlsx。"""
    file_path = Path(path)
    report = make_report(file_path.name)
    rows, warning = read_excel_rows(file_path)
    if warning:
        report["warnings"].append(warning)
        return report

    init_database(db_path)
    conn = get_connection(db_path)
    prereq_pairs = []
    try:
        for row_num, row in enumerate(rows, start=2):
            course_id = clean_text(get_field(row, ["course_id", "课程编号", "编号", "课程代码"]))
            course_name = clean_text(get_field(row, ["course_name", "课程名称", "名称"]))
            if not course_id or not course_name:
                report["skipped"] += 1
                report["errors"].append("第 " + str(row_num) + " 行缺少课程编号或名称")
                continue

            category = normalize_category(get_field(row, ["category", "course_type", "课程类别", "类别"], "专业选修"))
            english_name = clean_text(get_field(row, ["english_name", "英文名称"]))
            department = clean_text(get_field(row, ["department", "开课学院", "学院"], "资源与环境工程学院"))
            credits = to_float(get_field(row, ["credits", "课程学分", "学分"], 0))
            total_hours = to_float(get_field(row, ["total_hours", "总学时", "学时"], 0))
            theory_hours = to_float(get_field(row, ["theory_hours", "理论学时"], 0))
            experiment_hours = to_float(get_field(row, ["experiment_hours", "实验学时"], 0))
            computer_hours = to_float(get_field(row, ["computer_hours", "上机学时"], 0))
            practice_hours = to_float(get_field(row, ["practice_hours", "实践学时"], 0))
            recommended = clamp_semester(get_field(row, ["recommended_semester", "建议修读学期", "建议学期", "学期"], 1))
            min_sem = clamp_semester(get_field(row, ["min_semester", "最低修读学期", "最低学期"], 1))
            assessment = clean_text(get_field(row, ["assessment_type", "考核方式"], "考试"))
            description = clean_text(get_field(row, ["description", "课程简介", "简介"]))

            exists = conn.execute("SELECT 1 FROM courses WHERE course_id = ?", (course_id,)).fetchone()
            if exists:
                conn.execute(
                    """
                    UPDATE courses SET
                        course_name = ?, english_name = ?, category = ?, department = ?,
                        credits = ?, total_hours = ?, theory_hours = ?, experiment_hours = ?,
                        computer_hours = ?, practice_hours = ?, recommended_semester = ?,
                        min_semester = ?, assessment_type = ?, description = ?
                    WHERE course_id = ?
                    """,
                    (
                        course_name, english_name, category, department,
                        credits, total_hours, theory_hours, experiment_hours,
                        computer_hours, practice_hours, recommended,
                        min_sem, assessment, description, course_id,
                    ),
                )
                report["updated"] += 1
            else:
                conn.execute(
                    """
                    INSERT INTO courses (
                        course_id, course_name, english_name, category, department,
                        credits, total_hours, theory_hours, experiment_hours,
                        computer_hours, practice_hours, recommended_semester,
                        min_semester, assessment_type, description
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        course_id, course_name, english_name, category, department,
                        credits, total_hours, theory_hours, experiment_hours,
                        computer_hours, practice_hours, recommended,
                        min_sem, assessment, description,
                    ),
                )
                report["inserted"] += 1

            prereqs = split_items(get_field(row, ["prerequisites", "prerequisite", "先修课程", "先修"]))
            if prereqs:
                prereq_pairs.append((course_id, prereqs))

        # 所有课程都写入后再处理先修关系，防止顺序靠前的课程找不到先修课
        for course_id, prereqs in prereq_pairs:
            for token in prereqs:
                pre_id = find_course_id(conn, token)
                if not pre_id:
                    report["warnings"].append("课程 " + course_id + " 的先修课未找到: " + token)
                elif pre_id == course_id:
                    report["warnings"].append("已忽略课程 " + course_id + " 指向自身的先修关系")
                else:
                    conn.execute(
                        "INSERT OR IGNORE INTO prerequisites (course_id, prerequisite_id) VALUES (?, ?)",
                        (course_id, pre_id),
                    )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return report


def import_training_plan(path, db_path=None):
    """导入培养方案和先修关系表 training_plan.xlsx。"""
    file_path = Path(path)
    report = make_report(file_path.name)
    rows, warning = read_excel_rows(file_path)
    if warning:
        report["warnings"].append(warning)
        return report

    init_database(db_path)
    conn = get_connection(db_path)
    try:
        for row_num, row in enumerate(rows, start=2):
            plan_id = clean_text(get_field(row, ["plan_id", "培养方案编号"], DEFAULT_PLAN_ID))
            token = clean_text(get_field(row, ["course_id", "课程编号", "course_name", "课程名称"]))
            if not token:
                report["skipped"] += 1
                report["errors"].append("第 " + str(row_num) + " 行缺少课程编号或名称")
                continue

            course_id = find_course_id(conn, token)
            if not course_id:
                report["skipped"] += 1
                report["warnings"].append("第 " + str(row_num) + " 行课程尚未导入: " + token)
                continue

            recommended = clamp_semester(get_field(row, ["recommended_semester", "建议修读学期", "建议学期", "学期"], 1))
            min_sem = clamp_semester(get_field(row, ["min_semester", "最低修读学期", "最低学期"], 1))
            required_text = clean_text(get_field(row, ["is_required", "是否必修"]))
            is_required = 1 if required_text in ("1", "true", "True", "是", "必修") else 0

            conn.execute(
                "INSERT OR IGNORE INTO training_plans (plan_id, plan_name, major) VALUES (?, ?, ?)",
                (plan_id, plan_id + " 培养方案", "地理信息科学"),
            )
            exists = conn.execute(
                "SELECT 1 FROM plan_courses WHERE plan_id = ? AND course_id = ?",
                (plan_id, course_id),
            ).fetchone()
            if exists:
                conn.execute(
                    "UPDATE plan_courses SET recommended_semester = ?, min_semester = ?, is_required = ? WHERE plan_id = ? AND course_id = ?",
                    (recommended, min_sem, is_required, plan_id, course_id),
                )
                report["updated"] += 1
            else:
                conn.execute(
                    "INSERT INTO plan_courses (plan_id, course_id, recommended_semester, min_semester, is_required) VALUES (?, ?, ?, ?, ?)",
                    (plan_id, course_id, recommended, min_sem, is_required),
                )
                report["inserted"] += 1

            conn.execute(
                "UPDATE courses SET recommended_semester = ?, min_semester = ? WHERE course_id = ?",
                (recommended, min_sem, course_id),
            )
            for pre_token in split_items(get_field(row, ["prerequisites", "prerequisite", "先修课程", "先修"])):
                pre_id = find_course_id(conn, pre_token)
                if not pre_id:
                    report["warnings"].append("第 " + str(row_num) + " 行先修课未找到: " + pre_token)
                elif pre_id == course_id:
                    report["warnings"].append("第 " + str(row_num) + " 行已忽略自环先修: " + course_id)
                else:
                    conn.execute(
                        "INSERT OR IGNORE INTO prerequisites (course_id, prerequisite_id) VALUES (?, ?)",
                        (course_id, pre_id),
                    )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return report


def import_students(path, db_path=None, default_password=DEFAULT_IMPORT_PASSWORD):
    """导入学生表 students.xlsx。"""
    file_path = Path(path)
    report = make_report(file_path.name)
    rows, warning = read_excel_rows(file_path)
    if warning:
        report["warnings"].append(warning)
        return report

    init_database(db_path)
    conn = get_connection(db_path)
    try:
        for row_num, row in enumerate(rows, start=2):
            student_id = clean_text(get_field(row, ["student_id", "学号", "账号", "username"]))
            name = clean_text(get_field(row, ["name", "姓名"]))
            if not student_id or not name:
                report["skipped"] += 1
                report["errors"].append("第 " + str(row_num) + " 行缺少学号或姓名")
                continue

            major = clean_text(get_field(row, ["major", "专业"], "地理信息科学"))
            class_name = clean_text(get_field(row, ["class_name", "班级", "专业班级"]))
            grade = clean_text(get_field(row, ["grade", "年级"]))
            department = clean_text(get_field(row, ["department", "学院"], "资源与环境工程学院"))
            plan_id = clean_text(get_field(row, ["plan_id", "培养方案编号"], DEFAULT_PLAN_ID))
            password = clean_text(get_field(row, ["password", "密码"], default_password))
            team_text = clean_text(get_field(row, ["is_team_member", "小组成员"]))
            is_team = 1 if team_text in ("1", "true", "True", "是") else 0

            user_row = conn.execute(
                "SELECT user_id FROM users WHERE username = ? OR user_id = ?",
                (student_id, student_id),
            ).fetchone()
            if user_row:
                user_id = user_row["user_id"]
                conn.execute(
                    "UPDATE users SET name = ?, department = ?, updated_at = datetime('now', 'localtime') WHERE user_id = ?",
                    (name, department, user_id),
                )
                report["updated"] += 1
            else:
                user_id = student_id
                conn.execute(
                    "INSERT INTO users (user_id, username, password_hash, name, role, department) VALUES (?, ?, ?, ?, 'student', ?)",
                    (user_id, student_id, hash_password(password), name, department),
                )
                report["inserted"] += 1

            conn.execute(
                "INSERT OR IGNORE INTO training_plans (plan_id, plan_name, major) VALUES (?, ?, ?)",
                (plan_id, plan_id + " 培养方案", major),
            )
            stu_row = conn.execute("SELECT 1 FROM students WHERE student_id = ?", (student_id,)).fetchone()
            if stu_row:
                conn.execute(
                    "UPDATE students SET major = ?, class_name = ?, grade = ?, plan_id = ?, is_team_member = ? WHERE student_id = ?",
                    (major, class_name, grade, plan_id, is_team, student_id),
                )
            else:
                conn.execute(
                    "INSERT INTO students (student_id, user_id, major, class_name, grade, plan_id, is_team_member) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (student_id, user_id, major, class_name, grade, plan_id, is_team),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return report


def import_teachers(path, db_path=None, default_password=DEFAULT_IMPORT_PASSWORD):
    """导入教师表 teachers.xlsx。"""
    file_path = Path(path)
    report = make_report(file_path.name)
    rows, warning = read_excel_rows(file_path)
    if warning:
        report["warnings"].append(warning)
        return report

    init_database(db_path)
    conn = get_connection(db_path)
    try:
        for row_num, row in enumerate(rows, start=2):
            teacher_id = clean_text(get_field(row, ["teacher_id", "教师工号", "工号", "账号", "username"]))
            name = clean_text(get_field(row, ["name", "姓名", "教师姓名"]))
            if not teacher_id or not name:
                report["skipped"] += 1
                report["errors"].append("第 " + str(row_num) + " 行缺少教师工号或姓名")
                continue

            department = clean_text(get_field(row, ["department", "学院", "所属单位"], "资源与环境工程学院"))
            title = clean_text(get_field(row, ["title", "职称"]))
            email = clean_text(get_field(row, ["email", "邮箱"]))
            password = clean_text(get_field(row, ["password", "密码"], default_password))

            user_row = conn.execute(
                "SELECT user_id FROM users WHERE username = ? OR user_id = ?",
                (teacher_id, teacher_id),
            ).fetchone()
            if user_row:
                user_id = user_row["user_id"]
                conn.execute(
                    "UPDATE users SET name = ?, department = ?, updated_at = datetime('now', 'localtime') WHERE user_id = ?",
                    (name, department, user_id),
                )
                report["updated"] += 1
            else:
                user_id = teacher_id
                conn.execute(
                    "INSERT INTO users (user_id, username, password_hash, name, role, department) VALUES (?, ?, ?, ?, 'teacher', ?)",
                    (user_id, teacher_id, hash_password(password), name, department),
                )
                report["inserted"] += 1

            tea_row = conn.execute("SELECT 1 FROM teachers WHERE teacher_id = ?", (teacher_id,)).fetchone()
            if tea_row:
                conn.execute(
                    "UPDATE teachers SET department = ?, title = ?, email = ? WHERE teacher_id = ?",
                    (department, title, email, teacher_id),
                )
            else:
                conn.execute(
                    "INSERT INTO teachers (teacher_id, user_id, department, title, email) VALUES (?, ?, ?, ?, ?)",
                    (teacher_id, user_id, department, title, email),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return report


def import_teaching_plan(path, db_path=None):
    """导入教师开课计划表 teaching_plan.xlsx（支持同一教学班多行排课）。"""
    file_path = Path(path)
    report = make_report(file_path.name)
    rows, warning = read_excel_rows(file_path)
    if warning:
        report["warnings"].append(warning)
        return report

    init_database(db_path)
    conn = get_connection(db_path)
    seen_classes = set()  # 记录本次导入已处理过的教学班，避免重复翻倍添加时段
    try:
        for row_num, row in enumerate(rows, start=2):
            course_token = clean_text(get_field(row, ["course_id", "关联课程编号", "课程编号", "course_name", "课程名称"]))
            course_id = find_course_id(conn, course_token) if course_token else None
            if not course_id:
                report["skipped"] += 1
                report["warnings"].append("第 " + str(row_num) + " 行课程未找到: " + course_token)
                continue

            teacher_token = clean_text(get_field(row, ["teacher_id", "教师工号", "teacher_name", "教师姓名", "教师"]))
            teacher_row = conn.execute(
                """
                SELECT t.teacher_id FROM teachers t
                JOIN users u ON u.user_id = t.user_id
                WHERE t.teacher_id = ? OR u.name = ?
                LIMIT 1
                """,
                (teacher_token, teacher_token),
            ).fetchone()
            if not teacher_row:
                report["skipped"] += 1
                report["warnings"].append("第 " + str(row_num) + " 行教师未找到: " + teacher_token)
                continue

            teacher_id = teacher_row["teacher_id"]
            semester_id = clamp_semester(get_field(row, ["semester_id", "开课学期", "学期"], 1))
            class_number = clean_text(get_field(row, ["class_number", "班号"], "01")).zfill(2)
            class_id = clean_text(get_field(row, ["class_id", "教学班编号"]))
            if not class_id:
                class_id = course_id + "-S" + str(semester_id) + "-" + class_number
            class_name = clean_text(get_field(row, ["class_name", "教学班名称"]))
            capacity = max(1, to_int(get_field(row, ["capacity", "人数上限", "容量"], 60), 60))
            target_major = clean_text(get_field(row, ["target_major", "面向专业"], "地理信息科学"))
            target_grade = clean_text(get_field(row, ["target_grade", "面向年级"]))
            status = clean_text(get_field(row, ["status", "开课状态"], "开放"))

            if class_id not in seen_classes:
                exists = conn.execute("SELECT 1 FROM teaching_classes WHERE class_id = ?", (class_id,)).fetchone()
                if exists:
                    conn.execute(
                        """
                        UPDATE teaching_classes SET
                            teacher_id = ?, semester_id = ?, class_number = ?, class_name = ?,
                            capacity = ?, target_major = ?, target_grade = ?, status = ?
                        WHERE class_id = ?
                        """,
                        (teacher_id, semester_id, class_number, class_name, capacity, target_major, target_grade, status, class_id),
                    )
                    report["updated"] += 1
                else:
                    conn.execute(
                        """
                        INSERT INTO teaching_classes (
                            class_id, course_id, teacher_id, semester_id, class_number,
                            class_name, capacity, target_major, target_grade, status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (class_id, course_id, teacher_id, semester_id, class_number, class_name, capacity, target_major, target_grade, status),
                    )
                    report["inserted"] += 1
                # 先清掉该教学班旧的排课时段，再写入 Excel 里的新时段
                conn.execute("DELETE FROM schedules WHERE class_id = ?", (class_id,))
                seen_classes.add(class_id)

            classroom = clean_text(get_field(row, ["classroom", "上课地点", "地点", "教室"], "待定教室"))
            teaching_type = clean_text(get_field(row, ["teaching_type", "授课类型"], "理论课"))
            weekday_raw = get_field(row, ["weekday", "星期"], None)
            start_raw = get_field(row, ["start_period", "开始节次", "起始节次"], None)
            end_raw = get_field(row, ["end_period", "结束节次"], None)

            slots = []
            try:
                if weekday_raw is not None and start_raw is not None and end_raw is not None:
                    slots.append((parse_weekday(weekday_raw), to_int(start_raw), to_int(end_raw), classroom))
                else:
                    time_text = clean_text(get_field(row, ["schedule", "time", "上课时间", "时间"]))
                    if time_text:
                        slots = parse_schedule_text(time_text, classroom)
            except ValueError as exc:
                report["errors"].append("第 " + str(row_num) + " 行时间解析失败: " + str(exc))
                continue

            for day, start_p, end_p, room in slots:
                conn.execute(
                    "INSERT INTO schedules (class_id, weekday, start_period, end_period, classroom, teaching_type) VALUES (?, ?, ?, ?, ?, ?)",
                    (class_id, day, start_p, end_p, room, teaching_type),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return report


def import_all_from_dir(data_dir=None, db_path=None, default_password=DEFAULT_IMPORT_PASSWORD):
    """按依赖顺序导入 data 文件夹里的 5 个 Excel 文件。"""
    folder = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    init_database(db_path)
    return {
        "courses": import_courses(folder / "courses.xlsx", db_path),
        "training_plan": import_training_plan(folder / "training_plan.xlsx", db_path),
        "students": import_students(folder / "students.xlsx", db_path, default_password),
        "teachers": import_teachers(folder / "teachers.xlsx", db_path, default_password),
        "teaching_plan": import_teaching_plan(folder / "teaching_plan.xlsx", db_path),
    }


if __name__ == "__main__":
    reports = import_all_from_dir()
    for name in reports:
        rep = reports[name]
        print("[" + name + "] 新增:", rep["inserted"], "更新:", rep["updated"], "跳过:", rep["skipped"])
        for msg in rep["warnings"]:
            print("  提示:", msg)
        for msg in rep["errors"]:
            print("  错误:", msg)
