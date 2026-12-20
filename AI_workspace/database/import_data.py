"""只导入公共选修课程。"""
from contextlib import closing
from pathlib import Path
from math import isfinite
import sqlite3
from openpyxl import load_workbook
from models.course import normalize_category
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
            rows = book.worksheets[0].values
            header = [str(v).strip() for v in next(rows, ())]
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
