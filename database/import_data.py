"""完整八学期班表和单表公共选修课程导入。"""
from collections import Counter, defaultdict
from io import BytesIO
from contextlib import closing
from pathlib import Path
from math import isfinite
import sqlite3
from openpyxl import load_workbook
from models.course import normalize_category
from services.login_service import STAFF_PASSWORD, insert_account, require_admin
from services.teaching_service import TeachingService
from .init_db import DEFAULT_PLAN_ID
from .connection import get_connection

HEADERS = "课程编号 课程名称 课程类别 原课程归属（2024-2027级） 开课学院 学分 总学时 分类依据 原表行号".split()
PUBLIC = ("通识选修", "个性课程")


def number(value, label, integer=False):
    try:
        n = float(value)
        if isinstance(value, bool) or not isfinite(n) or n <= 0 or (integer and not n.is_integer()):
            raise ValueError
        return int(n) if integer else n
    except (ValueError, TypeError):
        raise ValueError(label + ("必须为正整数" if integer else "必须为正数")) from None


def save_row(db, values):
    code, name, cat, origin, dept, credits, hours, basis, line = values
    cat = normalize_category(cat)
    if cat not in PUBLIC:
        raise ValueError("仅接受通识选修课程、个性课程")
    credits = number(credits, "学分")
    hours = number(hours, "总学时", True)
    line = number(line, "原表行号", True) if line else None
    old = db.execute("SELECT category FROM courses WHERE course_id=?", (code,)).fetchone()
    if old and normalize_category(old[0]) not in PUBLIC:
        raise ValueError("编号与专业培养方案冲突")
    db.execute("""INSERT INTO courses(course_id,course_name,category,department,credits,total_hours)
                VALUES (?,?,?,?,?,?) ON CONFLICT(course_id) DO UPDATE SET
                course_name=excluded.course_name,category=excluded.category,
                department=excluded.department,credits=excluded.credits,total_hours=excluded.total_hours""",
               (code,name,cat,dept,credits,hours))
    db.execute("""INSERT INTO public_sources VALUES (?,?,?,?) ON CONFLICT(course_id) DO UPDATE SET
               classification=excluded.classification,basis=excluded.basis,source_row=excluded.source_row""",
               (code,origin,basis,line))
    return "updated" if old else "inserted"


def import_electives(path, db_path=None):
    report = dict(inserted=0, updated=0, failed=0, errors=[])
    try:
        if Path(path).suffix.lower() != ".xlsx":
            raise ValueError("请选择 .xlsx 文件")
        with closing(load_workbook(path, read_only=True, data_only=True)) as book:
            if len(book.sheetnames) != 1 or book.sheetnames[0] in SHEETS:
                raise ValueError("请使用完整班表导入，以免只导入首张表")
            rows = book.worksheets[0].values
            header = [str(v or "").strip() for v in next(rows, ())]
            bad = [h for h in HEADERS[:7] if header.count(h) != 1]
            if bad:
                raise ValueError("缺失或重复表头 " + "、".join(bad))
            seen = set()
            with closing(get_connection(db_path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                for i, row in enumerate(rows, 2):
                    if all(v is None for v in row):
                        continue
                    data = dict(zip(header, row))
                    values = [str(data[h]).strip() if data.get(h) is not None else "" for h in HEADERS]
                    db.execute("SAVEPOINT course_row")
                    try:
                        for h, v in zip(HEADERS[:7], values):
                            if not v:
                                raise ValueError(h + "为空")
                        if values[0] in seen:
                            raise ValueError("文件内编号重复")
                        key = save_row(db, values)
                        report[key] += 1
                        seen.add(values[0])
                    except (ValueError, OverflowError, sqlite3.IntegrityError) as exc:
                        db.execute("ROLLBACK TO course_row")
                        report["failed"] += 1
                        report["errors"].append(f"第{i}行 {values[0]} {exc}")
                    db.execute("RELEASE course_row")
                if not seen and not report["failed"]:
                    raise ValueError("没有课程数据")
    except Exception as exc:
        report.update(inserted=0, updated=0, failed=sum(report[k] for k in ("inserted","updated","failed")))
        report["errors"].append(f"文件导入失败，未提交任何课程。{exc}")
    return report


SHEETS = {
    "公共课程": HEADERS,
    "教师": "教师账号 姓名 学院 教师类别".split(),
    "教学班": "教学班编号 课程编号 课程名称 学期 班号 教师账号 容量".split(),
    "上课时段": "教学班编号 星期 开始节次 结束节次 教室".split(),
}
DOUBLE = {"高等数学A上", "高等数学A下", "大学物理B"}


def read_workbook(content):
    """返回按约定列名重排的行，保留原工作表行号。"""
    with closing(load_workbook(BytesIO(content), read_only=True, data_only=True)) as book:
        if not set(SHEETS).issubset(book.sheetnames):
            missing = "、".join(k for k in SHEETS if k not in book.sheetnames)
            raise ValueError("请选择完整教学班工作簿，缺少工作表：" + missing)
        tables = {}
        for title, columns in SHEETS.items():
            rows = book[title].values
            keys = [str(k or "").strip() for k in next(rows, ())]
            required = columns[:7] if title == "公共课程" else columns
            bad = [k for k in columns if keys.count(k) > 1 or (k in required and k not in keys)]
            if bad:
                raise ValueError(f"{title} 第1行：缺失或重复列 " + "、".join(bad))
            table = tables[title] = []
            for i, row in enumerate(rows, 2):
                if all(x is None for x in row):
                    continue
                cells = dict(zip(keys, row))
                values = tuple("" if cells.get(k) is None else str(cells[k]).strip() for k in columns)
                for k, v in zip(required, values):
                    if not v:
                        raise ValueError(f"{title} 第{i}行 {values[0]}：{k}为空")
                table.append((i, values))
            if not table:
                raise ValueError(f"{title} 工作表为空")
    return tables


def import_workbook(path, actor, tables, *, preview=True, strict_benchmark=True):
    """导入完整教学班工作簿。

    参数 strict_benchmark=False 时，基准数量（如 2196 班、2208 时段）仅作为 warnings 提醒，
    不阻断微调后的排课文件导入。
    """
    with closing(get_connection(path)) as db:
        require_admin(db, actor)
        if preview:
            with closing(sqlite3.connect(":memory:")) as snapshot:
                db.backup(snapshot)
                snapshot.execute("PRAGMA foreign_keys=ON")
                return _apply(snapshot, tables, strict_benchmark=strict_benchmark)
        with db:
            db.execute("BEGIN IMMEDIATE")
            require_admin(db, actor)
            return _apply(db, tables, strict_benchmark=strict_benchmark)


def _apply(db, tables, strict_benchmark=True):
    added = Counter()
    skipped = Counter()
    errors = []
    warnings = []
    conflicts = Counter()
    public = {}
    teachers = {}
    plan = {code: (name, term, required) for code, name, term, required in db.execute("""
        SELECT c.course_id,c.course_name,p.recommended_semester,p.is_required
        FROM courses c JOIN plan_courses p USING(course_id) WHERE p.plan_id=?""", (DEFAULT_PLAN_ID,))}

    def issue(sheet, i, key, msg):
        conflicts[sheet] += 1
        errors.append(f"{sheet} 第{i}行 {key}：{msg}")

    for i, values in tables["公共课程"]:
        code, name, category, origin, dept, credits, hours, basis, line = values
        try:
            cat = normalize_category(category)
            if cat not in PUBLIC or code in plan or code in public:
                raise ValueError("类别无效、编号重复或与培养方案冲突")
            info = (name, cat, dept, number(credits, "学分"), number(hours, "总学时", True),
                    origin, basis or "", number(line, "原表行号", True) if line else None)
            public[code] = (name, cat)
            old = db.execute("""SELECT course_name,category,department,credits,total_hours,
                classification,coalesce(basis,''),source_row FROM courses
                LEFT JOIN public_sources USING(course_id) WHERE course_id=?""", (code,)).fetchone()
            if old:
                if tuple(old) != info:
                    raise ValueError("已有课程资料不同，保留原记录")
                skipped["公共课程"] += 1
            else:
                save_row(db, values)
                added["公共课程"] += 1
        except (ValueError, OverflowError, sqlite3.IntegrityError) as exc:
            issue("公共课程", i, code, exc)

    for i, (account, name, department, kind) in tables["教师"]:
        if account in teachers:
            issue("教师", i, account, "教师账号重复")
            continue
        teachers[account] = kind
        old = db.execute("""SELECT teacher_id,name,t.department,role,username FROM users
            LEFT JOIN teachers t USING(user_id) WHERE username=? OR user_id=?""", (account, account)).fetchone()
        if old:
            if tuple(old) != (account, name, department, "teacher", account):
                issue("教师", i, account, "账号身份、姓名或学院与原记录冲突")
            else:
                skipped["教师"] += 1
        else:
            try:
                insert_account(db, account, name, "teacher", STAFF_PASSWORD, department)
                added["教师"] += 1
            except sqlite3.IntegrityError as exc:
                issue("教师", i, account, exc)

    classes, counts = _parse_classes(tables["教学班"], plan, public, teachers, issue)
    slots, existing = _validate_slots(db, tables["上课时段"], classes, plan, public, issue)
    templates = {}
    for cid, (i, code, name, term, num, teacher, capacity) in classes.items():
        times = sorted(slots[cid])
        expected = 2 if code in plan and name in DOUBLE else 1
        if len(times) != expected or counts[code,term] > (2 if code in public else 1):
            issue("教学班", i, cid, f"班数超限或每周时段数不等于 {expected}")
            continue
        if code in public:
            info = teacher, capacity, times
            if templates.setdefault((code,num), info) != info:
                issue("教学班", i, cid, "公共课跨学期教师、容量或时段不一致")
                continue
        old = db.execute("""SELECT class_id,course_id,semester_id,class_number,teacher_id,capacity
            FROM teaching_classes WHERE class_id=? OR (course_id=? AND semester_id=? AND class_number=?)""",
                         (cid,code,term,num)).fetchone()
        record = (cid,code,term,num,teacher,capacity)
        if old:
            if tuple(old) != record or sorted(existing[cid]) != times:
                issue("教学班", i, cid, "已有班号或排课不同，保留原班及选课")
                continue
            skipped["教学班"] += 1
            skipped["上课时段"] += len(times)
        elif not errors:
            db.execute("""INSERT INTO teaching_classes
                (class_id,course_id,semester_id,class_number,teacher_id,capacity,class_name)
                VALUES (?,?,?,?,?,?,?)""", (*record, name + num + "班"))
            TeachingService._save_slots(db, cid, times)
            added["教学班"] += 1
            added["上课时段"] += len(times)

    target_messages = errors if strict_benchmark else warnings
    _check_totals(tables, classes, counts, plan, public, templates, teachers, target_messages)
    if errors:
        db.rollback()
        added.clear()
    return dict(added=added, skipped=skipped, conflicts=conflicts, errors=errors, warnings=warnings)


def _parse_classes(rows, plan, public, teachers, issue):
    classes = {}
    counts = Counter()
    for i, (cid, code, name, sem, num, teacher, cap) in rows:
        try:
            term = number(sem, "学期", True)
            capacity = number(cap, "容量", True)
            num = num.zfill(2)
            if cid in classes or not 1 <= term <= 8 or cid != f"{code}-S{term}-{num}":
                raise ValueError("教学班编号重复、学期越界或编号格式不匹配")
            if teacher not in teachers:
                raise ValueError(f"教师表中不存在账号 {teacher}")
            if code in plan:
                title, first, required = plan[code]
                if term < first or (term-first) % 2:
                    raise ValueError("开班学期与培养方案周期不符")
            elif code in public:
                title, required = public[code][0], False
            else:
                raise ValueError(f"未找到课程 {code}")
            if title != name:
                raise ValueError(f"课程名称与 {title} 不一致")
            low, high = (30, 60) if required else (15, 40)
            if not low <= capacity <= high:
                raise ValueError(f"容量应为 {low}–{high} 人")
            counts[code, term] += 1
            classes[cid] = (i, code, name, term, num, teacher, capacity)
        except ValueError as exc:
            issue("教学班", i, cid, exc)
    return classes, counts


def _validate_slots(db, rows, classes, plan, public, issue):
    slots = defaultdict(list)
    existing = defaultdict(list)
    occupied = {}
    for cid, term, teacher, day, a, b, room in db.execute("""
            SELECT class_id,semester_id,teacher_id,weekday,start_period,end_period,classroom
            FROM teaching_classes JOIN schedules USING(class_id)"""):
        existing[cid].append((day,a,b,room))
        for period in range(a, b+1):
            for resource in (("教师",teacher), ("教室",room.strip().casefold())):
                occupied[term,day,period,resource] = cid

    recommended = {}
    for i, (cid, weekday, start, end, room) in rows:
        try:
            if cid not in classes:
                raise ValueError("没有对应的有效教学班")
            _, code, _, term, _, teacher, _ = classes[cid]
            day = number(weekday, "星期", True) - 1
            a, b = number(start, "开始节次", True), number(end, "结束节次", True)
            allowed = (9,) if code in public else (1,3,5,7)
            if day > 4 or a not in allowed or b != a+1:
                raise ValueError("仅限工作日，方案课程排白天双节，公共课排第9–10节")
            if any(old[0] == day for old in slots[cid]):
                raise ValueError("同一班的两次课必须在不同天")
            for period in (a,b):
                for resource in (("教师",teacher), ("教室",room.casefold())):
                    key = term,day,period,resource
                    other = occupied.setdefault(key,cid)
                    if other != cid:
                        raise ValueError(f"{resource[0]}与 {other} 冲突")
            if code in plan and plan[code][1:] == (term, 1):
                other = recommended.setdefault((term,day,a),cid)
                if other != cid:
                    raise ValueError(f"同一学期推荐必修与 {other} 冲突")
            slots[cid].append((day,a,b,room))
        except ValueError as exc:
            issue("上课时段", i, cid, exc)
    return slots, existing


def _check_totals(tables, classes, counts, plan, public, templates, teachers, errors):
    plan_totals = Counter(r[3] for r in classes.values() if r[1] in plan)
    for term, expected in enumerate((9, 13, 20, 24, 28, 34, 33, 35), 1):
        if plan_totals[term] != expected:
            errors.append(f"第 {term} 学期应有 {expected} 个方案班，实际有 {plan_totals[term]} 个。")
    if len(classes) != 2196 or len(tables["上课时段"]) != 2208:
        errors.append("完整班表应有 2,196 个教学班、2,208 条时段记录。")
    if Counter(cat for _,cat in public.values()) != Counter({"通识选修":160, "个性课程":40}):
        errors.append("公共课程应包括 160 门通识选修和 40 门个性课程。")
    if len(templates) != 250 or any(counts[code,term] == 0 for code in public for term in range(1,9)):
        errors.append("公共课应每学期覆盖 200 门、固定 250 班。")
    staff = {r[5] for r in classes.values() if r[1] in plan}
    extra = {r[5] for r in classes.values() if r[1] in public}
    if len(staff) != 20 or len(extra) < 50 or staff & extra:
        errors.append("检查教学班的授课教师：20 名培养方案教师与至少 50 名公共课教师须分别安排。")
    if staff and extra:
        plan_kinds = {teachers[t] for t in staff}
        public_kinds = {teachers[t] for t in extra}
        if len(plan_kinds) != 1 or len(public_kinds) != 1 or plan_kinds == public_kinds:
            errors.append("教师类别须区分培养方案和公共课程，且与授课范围一致。")
