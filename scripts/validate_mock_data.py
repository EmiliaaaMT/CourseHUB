# -*- coding: utf-8 -*-
"""CourseHUB 第二版模拟教务数据校验脚本。

检查项目：
1. 工作簿工作表名、表头、字段类型（文本保留前导零）、编号唯一性。
2. 课程规模、教师规模、管理员与 0 学生账号。
3. 教学班数量与上课时段数量（逐学期 + 总计，对照规则文档验收表）。
4. 教师冲突、教室冲突、同一教学班时段重叠、非法星期/节次、容量范围。
5. 推荐必修课程两两无时间冲突；每周两次课程不同天。
6. 公共选修固定班表跨 8 学期完全一致；平行班分布检查；单教师每晚最多 1 班。
7. 培养方案开课周期（S, S+2, ... <= 8）与先修关系（无自环/环路、开课顺序、同修例外）。
8. 教师及管理员账号表与教学班工作簿教师表 1:1 匹配、初始密码统一 123456。
9. 第 5、6 学期仅靠推荐必修后的学分缺口可被不冲突选修课补足至 15–35 学分。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple

from openpyxl import load_workbook

REQUIRED_CATEGORIES = {"通识必修", "学科基础", "专业必修"}
TWICE_WEEKLY_COURSES = {"高等数学A上", "高等数学A下", "大学物理B"}
CONCURRENT_ALLOWED = {
    ("10153113042", "10153121060"),  # 大学物理B 与 高等数学A下
    ("10104112033", "10105111002"),  # 地理信息系统工程B 与 空间数据库原理
}

# 《模拟数据生成规则.md（第二版）》第 4 节验收基准
EXPECTED_BY_SEMESTER = {
    1: {"rec_req": 9, "rec_elec": 0, "plan_cls": 9, "pub_cls": 250, "total_cls": 259, "slots": 260},
    2: {"rec_req": 12, "rec_elec": 1, "plan_cls": 13, "pub_cls": 250, "total_cls": 263, "slots": 265},
    3: {"rec_req": 10, "rec_elec": 1, "plan_cls": 20, "pub_cls": 250, "total_cls": 270, "slots": 271},
    4: {"rec_req": 9, "rec_elec": 2, "plan_cls": 24, "pub_cls": 250, "total_cls": 274, "slots": 276},
    5: {"rec_req": 3, "rec_elec": 5, "plan_cls": 28, "pub_cls": 250, "total_cls": 278, "slots": 279},
    6: {"rec_req": 4, "rec_elec": 6, "plan_cls": 34, "pub_cls": 250, "total_cls": 284, "slots": 286},
    7: {"rec_req": 1, "rec_elec": 4, "plan_cls": 33, "pub_cls": 250, "total_cls": 283, "slots": 284},
    8: {"rec_req": 1, "rec_elec": 0, "plan_cls": 35, "pub_cls": 250, "total_cls": 285, "slots": 287},
}

EXPECTED_SHEETS = ["公共课程", "教师", "教学班", "上课时段"]
EXPECTED_HEADERS = {
    "公共课程": [
        "课程编号", "课程名称", "课程类别", "原课程归属（2024-2027级）",
        "开课学院", "学分", "总学时", "分类依据", "原表行号",
    ],
    "教师": ["教师账号", "姓名", "学院", "教师类别"],
    "教学班": ["教学班编号", "课程编号", "课程名称", "学期", "班号", "教师账号", "容量"],
    "上课时段": ["教学班编号", "星期", "开始节次", "结束节次", "教室"],
}
EXPECTED_ACCOUNT_HEADERS = ["角色", "姓名", "账号", "初始密码", "所属学院或部门"]
CLASS_ID_RE = re.compile(r"^(.+)-S([1-8])-(\d{2})$")


def _intervals_overlap(s1: int, e1: int, s2: int, e2: int) -> bool:
    return max(s1, s2) <= min(e1, e2)


def _check_prereq_dag(plan_courses: Dict[str, dict], errors: List[str]) -> None:
    """检查先修关系无自环、无环路、编号存在，并核对推荐学期顺序。"""
    state: Dict[str, int] = {}  # 0=未访问, 1=访问中, 2=已完成

    def dfs(cid: str, path: List[str]) -> None:
        state[cid] = 1
        for pre in plan_courses[cid]["prereqs"]:
            if pre == cid:
                errors.append(f"[先修自环] 课程 {cid} 依赖自身")
                continue
            if pre not in plan_courses:
                errors.append(f"[先修缺失] 课程 {cid} 的先修课程 {pre} 不存在")
                continue
            if state.get(pre, 0) == 1:
                errors.append(f"[先修循环] {' -> '.join(path + [pre])}")
            elif state.get(pre, 0) == 0:
                dfs(pre, path + [pre])
        state[cid] = 2

    for cid in sorted(plan_courses):
        if state.get(cid, 0) == 0:
            dfs(cid, [cid])

    for cid, info in sorted(plan_courses.items()):
        s_course = info["rec_sem"]
        for pre in info["prereqs"]:
            if pre not in plan_courses:
                continue
            s_pre = plan_courses[pre]["rec_sem"]
            if (cid, pre) in CONCURRENT_ALLOWED:
                if s_pre > s_course:
                    errors.append(
                        f"[先修学期倒挂] 同修课程 {cid}(S{s_course}) 的先修 {pre}(S{s_pre}) 建议学期更晚"
                    )
            elif s_pre >= s_course:
                errors.append(
                    f"[先修学期倒挂] 课程 {cid}(S{s_course}) 的先修 {pre}(S{s_pre}) 未早于目标学期"
                )


def _check_eighth_semester_completable(
    plan_courses: Dict[str, dict],
    classes_by_course: Dict[str, Set[int]],
    errors: List[str],
    warnings: List[str],
) -> None:
    """按培养方案正常进度模拟：检查每门课能否在 S8 结束前找到开课学期且满足先修。"""
    pass_sem: Dict[str, int] = {}
    for cid, info in sorted(plan_courses.items(), key=lambda kv: (kv[1]["rec_sem"], kv[0])):
        pass_sem[cid] = info["rec_sem"]

    for cid, info in sorted(plan_courses.items()):
        rec = info["rec_sem"]
        expected_sems = set(range(rec, 9, 2))
        actual_sems = classes_by_course.get(cid, set())
        if actual_sems != expected_sems:
            errors.append(
                f"[开课周期] {cid}({info['name']}) 预期学期={sorted(expected_sems)}, 实际={sorted(actual_sems)}"
            )
        for pre in info["prereqs"]:
            if pre not in classes_by_course:
                errors.append(f"[先修无开课] {cid} 的先修 {pre} 无任何开班")
                continue
            earliest_pre = min(classes_by_course[pre])
            if (cid, pre) in CONCURRENT_ALLOWED:
                if earliest_pre > rec:
                    warnings.append(f"[同修风险] {cid}(S{rec}) 与 {pre}(首开S{earliest_pre}) 无法按建议学期同修")
            else:
                if earliest_pre >= rec:
                    errors.append(f"[先修不可达] {cid}(S{rec}) 的先修 {pre} 最早开于 S{earliest_pre}")


def validate(
    gis_json_path: Path,
    classes_xlsx_path: Path,
    accounts_xlsx_path: Path,
) -> Dict[str, object]:
    errors: List[str] = []
    warnings: List[str] = []

    # 1. 读取培养方案 JSON
    with gis_json_path.open("r", encoding="utf-8") as f:
        raw_gis = json.load(f)
    plan_courses: Dict[str, dict] = {}
    for item in raw_gis:
        cid = str(item[0]).strip()
        plan_courses[cid] = {
            "id": cid,
            "name": str(item[1]).strip(),
            "dept": str(item[2]).strip(),
            "category": str(item[3]).strip(),
            "credits": float(item[4]),
            "hours": int(item[5]),
            "rec_sem": int(item[6]),
            "prereqs": [str(p).strip() for p in item[7]],
        }
    if len(plan_courses) != 68:
        errors.append(f"[培养方案] 课程数应为 68，实际为 {len(plan_courses)}")

    _check_prereq_dag(plan_courses, errors)

    # 2. 检查主工作簿结构
    wb = load_workbook(classes_xlsx_path, data_only=True)
    if wb.sheetnames != EXPECTED_SHEETS:
        errors.append(f"[工作簿] 工作表名不匹配: 实际={wb.sheetnames}, 预期={EXPECTED_SHEETS}")
        return {"ok": False, "errors": errors, "warnings": warnings}

    for sname in EXPECTED_SHEETS:
        ws = wb[sname]
        header = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
        if header != EXPECTED_HEADERS[sname]:
            errors.append(f"[表头] {sname} 不匹配: 实际={header}, 预期={EXPECTED_HEADERS[sname]}")

    # 3. 公共课程表
    pub_courses: Dict[str, dict] = {}
    for rno, vals in enumerate(wb["公共课程"].iter_rows(min_row=2, values_only=True), start=2):
        cid = str(vals[0]).strip() if vals[0] is not None else ""
        if not isinstance(vals[0], str):
            errors.append(f"[文本类型] 公共课程第 {rno} 行课程编号应为文本")
        if cid in pub_courses:
            errors.append(f"[重复课程] 公共课程第 {rno} 行编号重复: {cid}")
        pub_courses[cid] = {
            "id": cid,
            "name": str(vals[1]).strip(),
            "category": str(vals[2]).strip(),
            "group": str(vals[3]).strip(),
            "dept": str(vals[4]).strip(),
            "credits": float(vals[5]),
            "hours": int(vals[6]),
        }
    if len(pub_courses) != 200:
        errors.append(f"[公共课程] 数量应为 200，实际为 {len(pub_courses)}")
    if set(pub_courses) & set(plan_courses):
        errors.append(f"[编号冲突] 公共课程与培养方案课程编号重复: {sorted(set(pub_courses) & set(plan_courses))}")

    all_courses = {**plan_courses, **pub_courses}

    # 4. 教师表
    teachers: Dict[str, dict] = {}
    teacher_names: Set[str] = set()
    for rno, vals in enumerate(wb["教师"].iter_rows(min_row=2, values_only=True), start=2):
        tid = str(vals[0]).strip() if vals[0] is not None else ""
        name = str(vals[1]).strip() if vals[1] is not None else ""
        dept = str(vals[2]).strip() if vals[2] is not None else ""
        ttype = str(vals[3]).strip() if vals[3] is not None else ""
        if not isinstance(vals[0], str):
            errors.append(f"[文本类型] 教师第 {rno} 行账号应为文本")
        if tid in teachers:
            errors.append(f"[重复教师] 第 {rno} 行账号重复: {tid}")
        if name in teacher_names:
            warnings.append(f"[重名提示] 教师姓名重复: {name} ({tid})")
        if ttype not in {"培养方案教师", "公共课教师"}:
            errors.append(f"[教师类别] 第 {rno} 行类别异常: {ttype}")
        teacher_names.add(name)
        teachers[tid] = {"id": tid, "name": name, "dept": dept, "type": ttype}

    plan_teacher_count = sum(1 for t in teachers.values() if t["type"] == "培养方案教师")
    pub_teacher_count = sum(1 for t in teachers.values() if t["type"] == "公共课教师")
    if plan_teacher_count != 20:
        errors.append(f"[教师数量] 培养方案教师应为 20 人，实际 {plan_teacher_count}")
    if pub_teacher_count < 50:
        errors.append(f"[教师数量] 公共课教师至少 50 人，实际 {pub_teacher_count}")

    # 5. 教学班表
    classes: Dict[str, dict] = {}
    combo_seen: Set[Tuple[str, int, str]] = set()
    classes_by_plan_course: Dict[str, Set[int]] = defaultdict(set)
    sem_stats = {s: Counter() for s in range(1, 9)}

    for rno, vals in enumerate(wb["教学班"].iter_rows(min_row=2, values_only=True), start=2):
        class_id, course_id, course_name, sem, class_num, teacher_id, cap = vals
        for col_label, raw_val in (("教学班编号", class_id), ("课程编号", course_id), ("班号", class_num), ("教师账号", teacher_id)):
            if not isinstance(raw_val, str):
                errors.append(f"[文本类型] 教学班第 {rno} 行 {col_label} 应为文本")

        class_id = str(class_id).strip()
        course_id = str(course_id).strip()
        course_name = str(course_name).strip()
        sem = int(sem)
        class_num = str(class_num).strip()
        teacher_id = str(teacher_id).strip()
        cap = int(cap)

        m = CLASS_ID_RE.match(class_id)
        if not m or m.group(1) != course_id or int(m.group(2)) != sem or m.group(3) != class_num:
            errors.append(f"[编号格式] 教学班第 {rno} 行编号不符合 课程编号-S学期-班号: {class_id}")

        if class_id in classes:
            errors.append(f"[重复教学班编号] 第 {rno} 行: {class_id}")
        combo = (course_id, sem, class_num)
        if combo in combo_seen:
            errors.append(f"[重复开班组合] 第 {rno} 行: {combo}")
        combo_seen.add(combo)

        if course_id not in all_courses:
            errors.append(f"[未知课程] 教学班第 {rno} 行课程不存在: {course_id}")
            continue
        course = all_courses[course_id]
        if course["name"] != course_name:
            errors.append(f"[课程名不一致] {class_id}: 表中={course_name}, 源={course['name']}")
        if teacher_id not in teachers:
            errors.append(f"[未知教师] {class_id}: {teacher_id}")

        # 容量与教师类别校验
        is_plan = course_id in plan_courses
        if is_plan:
            classes_by_plan_course[course_id].add(sem)
            sem_stats[sem]["plan_cls"] += 1
            if course["category"] in REQUIRED_CATEGORIES:
                if not (30 <= cap <= 60):
                    errors.append(f"[容量越界] 必修班 {class_id} 容量={cap} (应为 30-60)")
            else:
                if not (15 <= cap <= 40):
                    errors.append(f"[容量越界] 专选班 {class_id} 容量={cap} (应为 15-40)")
            if teacher_id in teachers and teachers[teacher_id]["type"] != "培养方案教师":
                errors.append(f"[教师类别错配] 方案班 {class_id} 分配了公共课教师 {teacher_id}")
        else:
            sem_stats[sem]["pub_cls"] += 1
            if not (15 <= cap <= 40):
                errors.append(f"[容量越界] 公共班 {class_id} 容量={cap} (应为 15-40)")
            if teacher_id in teachers and teachers[teacher_id]["type"] != "公共课教师":
                errors.append(f"[教师类别错配] 公共班 {class_id} 分配了培养方案教师 {teacher_id}")

        classes[class_id] = {
            "class_id": class_id,
            "course_id": course_id,
            "course_name": course_name,
            "sem": sem,
            "class_num": class_num,
            "teacher_id": teacher_id,
            "cap": cap,
            "is_plan": is_plan,
        }

    # 6. 上课时段表
    slots_by_class: Dict[str, List[Tuple[int, int, int, str]]] = defaultdict(list)
    for rno, vals in enumerate(wb["上课时段"].iter_rows(min_row=2, values_only=True), start=2):
        class_id, weekday, start_p, end_p, room = vals
        if not isinstance(class_id, str):
            errors.append(f"[文本类型] 上课时段第 {rno} 行教学班编号应为文本")
        class_id = str(class_id).strip()
        weekday = int(weekday)
        start_p = int(start_p)
        end_p = int(end_p)
        room = str(room).strip()

        if class_id not in classes:
            errors.append(f"[悬空时段] 第 {rno} 行找不到教学班: {class_id}")
            continue
        if weekday not in (1, 2, 3, 4, 5):
            errors.append(f"[非法星期] {class_id} 星期={weekday} (仅允许 1-5)")
        if end_p - start_p != 1 or (start_p, end_p) not in {(1, 2), (3, 4), (5, 6), (7, 8), (9, 10)}:
            errors.append(f"[非法节次] {class_id} 节次={start_p}-{end_p}")
        if not room:
            errors.append(f"[空教室] {class_id} 第 {rno} 行教室为空")

        cls = classes[class_id]
        if cls["is_plan"] and (start_p, end_p) == (9, 10):
            errors.append(f"[时段越界] 方案班 {class_id} 不得排在第 9-10 节")
        if not cls["is_plan"] and (start_p, end_p) != (9, 10):
            errors.append(f"[时段越界] 公共班 {class_id} 必须排在第 9-10 节，实际 {start_p}-{end_p}")

        slots_by_class[class_id].append((weekday, start_p, end_p, room))
        sem_stats[cls["sem"]]["slots"] += 1

    # 7. 每班时段数、班内不重叠、每周两次课不同天
    for class_id, cls in sorted(classes.items()):
        c_slots = slots_by_class.get(class_id, [])
        expected_n = 2 if (cls["is_plan"] and cls["course_name"] in TWICE_WEEKLY_COURSES) else 1
        if len(c_slots) != expected_n:
            errors.append(f"[时段数量] {class_id} 预期 {expected_n} 条，实际 {len(c_slots)} 条")
        for i in range(len(c_slots)):
            for j in range(i + 1, len(c_slots)):
                if c_slots[i][0] == c_slots[j][0] and _intervals_overlap(
                    c_slots[i][1], c_slots[i][2], c_slots[j][1], c_slots[j][2]
                ):
                    errors.append(f"[班内重叠] {class_id}: {c_slots[i]} 与 {c_slots[j]}")
        if expected_n == 2 and len(c_slots) == 2 and c_slots[0][0] == c_slots[1][0]:
            errors.append(f"[同天双课] {class_id} 两次课排在同一天: 周{c_slots[0][0]}")

    # 8. 教师冲突、教室冲突、推荐必修课程冲突
    teacher_conflict_count = 0
    room_conflict_count = 0
    req_conflict_count = 0

    for sem in range(1, 9):
        teacher_slots: Dict[str, List[Tuple[int, int, int, str]]] = defaultdict(list)
        room_slots: Dict[str, List[Tuple[int, int, int, str]]] = defaultdict(list)
        rec_req_slots: List[Tuple[int, int, int, str]] = []

        for class_id, cls in classes.items():
            if cls["sem"] != sem:
                continue
            for wd, sp, ep, room in slots_by_class.get(class_id, []):
                for owd, osp, oep, oid in teacher_slots[cls["teacher_id"]]:
                    if wd == owd and _intervals_overlap(sp, ep, osp, oep):
                        teacher_conflict_count += 1
                        errors.append(f"[教师冲突] S{sem} 教师={cls['teacher_id']} {class_id} 与 {oid}")
                teacher_slots[cls["teacher_id"]].append((wd, sp, ep, class_id))

                for owd, osp, oep, oid in room_slots[room]:
                    if wd == owd and _intervals_overlap(sp, ep, osp, oep):
                        room_conflict_count += 1
                        errors.append(f"[教室冲突] S{sem} 教室={room} {class_id} 与 {oid}")
                room_slots[room].append((wd, sp, ep, class_id))

                if cls["is_plan"]:
                    pc = plan_courses[cls["course_id"]]
                    if pc["rec_sem"] == sem and pc["category"] in REQUIRED_CATEGORIES:
                        for owd, osp, oep, oid in rec_req_slots:
                            if wd == owd and _intervals_overlap(sp, ep, osp, oep):
                                req_conflict_count += 1
                                errors.append(f"[必修冲突] S{sem} {class_id} 与 {oid}")
                        rec_req_slots.append((wd, sp, ep, class_id))

    # 9. 公共课跨 8 学期一致性 + 双班分布 + 150单班/50双班
    pub_template_by_key: Dict[Tuple[str, str], Dict[int, tuple]] = defaultdict(dict)
    pub_days_by_course: Dict[str, List[int]] = defaultdict(list)
    pub_evening_load = Counter()
    pub_teacher_evening = Counter()

    for class_id, cls in classes.items():
        if cls["is_plan"]:
            continue
        c_slots = slots_by_class.get(class_id, [])
        if len(c_slots) != 1:
            continue
        wd, sp, ep, room = c_slots[0]
        key = (cls["course_id"], cls["class_num"])
        pub_template_by_key[key][cls["sem"]] = (cls["teacher_id"], wd, sp, ep, room, cls["cap"])
        if cls["sem"] == 1:
            pub_days_by_course[cls["course_id"]].append(wd)
            pub_evening_load[wd] += 1
            pub_teacher_evening[(cls["teacher_id"], wd)] += 1

    pub_consistency_errors = 0
    for key, sem_map in sorted(pub_template_by_key.items()):
        if set(sem_map) != set(range(1, 9)):
            pub_consistency_errors += 1
            errors.append(f"[公共课缺学期] {key} 仅出现在 {sorted(sem_map)}")
            continue
        if len(set(sem_map.values())) != 1:
            pub_consistency_errors += 1
            errors.append(f"[公共课不一致] {key} 跨学期字段不同: {sem_map}")

    two_class_courses = [cid for cid, days in pub_days_by_course.items() if len(days) == 2]
    one_class_courses = [cid for cid, days in pub_days_by_course.items() if len(days) == 1]
    if len(two_class_courses) != 50 or len(one_class_courses) != 150:
        errors.append(
            f"[公共班分布] 预期 50 门双班 + 150 门单班，实际 {len(two_class_courses)} 双班 + {len(one_class_courses)} 单班"
        )
    same_night_parallel = sum(1 for cid in two_class_courses if len(set(pub_days_by_course[cid])) < 2)
    if same_night_parallel > 0:
        warnings.append(f"[平行班同晚] 有 {same_night_parallel} 门双班公共课的两个班在同一晚")

    # 10. 逐学期验收表核对 + S5/S6 可补足 15 学分检查
    semester_report = []
    for sem in range(1, 9):
        exp = EXPECTED_BY_SEMESTER[sem]
        rec_req = sum(1 for c in plan_courses.values() if c["rec_sem"] == sem and c["category"] in REQUIRED_CATEGORIES)
        rec_elec = sum(1 for c in plan_courses.values() if c["rec_sem"] == sem and c["category"] == "专业选修")
        plan_cls = sem_stats[sem]["plan_cls"]
        pub_cls = sem_stats[sem]["pub_cls"]
        total_cls = plan_cls + pub_cls
        slots = sem_stats[sem]["slots"]

        row_ok = (
            rec_req == exp["rec_req"]
            and rec_elec == exp["rec_elec"]
            and plan_cls == exp["plan_cls"]
            and pub_cls == exp["pub_cls"]
            and total_cls == exp["total_cls"]
            and slots == exp["slots"]
        )
        if not row_ok:
            errors.append(
                f"[验收数量不符] S{sem}: 实际=(必修{rec_req},专选{rec_elec},方案班{plan_cls},公共班{pub_cls},合计{total_cls},时段{slots}) "
                f"预期={exp}"
            )
        semester_report.append({
            "semester": sem,
            "rec_req": rec_req,
            "rec_elec": rec_elec,
            "plan_cls": plan_cls,
            "pub_cls": pub_cls,
            "total_cls": total_cls,
            "slots": slots,
        })

    # 检查 S1–S6 推荐必修 + 无冲突选修课能否达到至少 15 学分
    credit_fill_check = {}
    for sem in (5, 6):
        req_slots = set()
        req_credits = 0.0
        for cid, cls in classes.items():
            if cls["sem"] != sem or not cls["is_plan"]:
                continue
            pc = plan_courses[cls["course_id"]]
            if pc["rec_sem"] == sem and pc["category"] in REQUIRED_CATEGORIES:
                req_credits += pc["credits"]
                for wd, sp, ep, _ in slots_by_class[cid]:
                    req_slots.add((wd, sp, ep))
        # 计算不冲突的可选课程（专业选修推荐+公共课）最大可补学分
        free_major_elec_credits = 0.0
        for cid, cls in classes.items():
            if cls["sem"] != sem or not cls["is_plan"]:
                continue
            pc = plan_courses[cls["course_id"]]
            if pc["category"] == "专业选修" and pc["rec_sem"] <= sem:
                if all((wd, sp, ep) not in req_slots for wd, sp, ep, _ in slots_by_class[cid]):
                    free_major_elec_credits += pc["credits"]
        credit_fill_check[f"S{sem}"] = {
            "required_credits": req_credits,
            "gap_to_15": round(max(0.0, 15.0 - req_credits), 2),
            "non_conflicting_major_elective_credits": round(free_major_elec_credits, 2),
            "public_evening_classes_available": sem_stats[sem]["pub_cls"],
        }
        if req_credits < 15.0 and free_major_elec_credits + sem_stats[sem]["pub_cls"] < (15.0 - req_credits):
            errors.append(f"[学分不足] S{sem} 无法通过不冲突选修课补足 15 学分")

    # 11. 检查开课周期与先修可达性
    _check_eighth_semester_completable(plan_courses, classes_by_plan_course, errors, warnings)

    # 12. 教师及管理员账号表核对
    wb_acc = load_workbook(accounts_xlsx_path, data_only=True)
    ws_acc = wb_acc[wb_acc.sheetnames[0]]
    acc_header = [str(c.value).strip() if c.value is not None else "" for c in ws_acc[1]]
    if acc_header != EXPECTED_ACCOUNT_HEADERS:
        errors.append(f"[账号表头] 不匹配: 实际={acc_header}, 预期={EXPECTED_ACCOUNT_HEADERS}")

    admins = []
    acc_teachers: Dict[str, tuple] = {}
    students = []
    for rno, vals in enumerate(ws_acc.iter_rows(min_row=2, values_only=True), start=2):
        role, name, account, pwd, dept = vals
        if not isinstance(account, str) or not isinstance(pwd, str):
            errors.append(f"[文本类型] 账号表第 {rno} 行账号或密码应为文本")
        role = str(role).strip()
        name = str(name).strip()
        account = str(account).strip()
        pwd = str(pwd).strip()
        dept = str(dept).strip()

        if pwd != "123456":
            errors.append(f"[初始密码] 账号 {account} 密码应为 123456，实际={pwd}")
        if role == "管理员":
            admins.append((account, name, dept))
        elif role == "教师":
            if account in acc_teachers:
                errors.append(f"[重复账号] 教师账号重复: {account}")
            acc_teachers[account] = (name, dept)
        elif role == "学生":
            students.append(account)
        else:
            errors.append(f"[未知角色] 账号表第 {rno} 行: {role}")

    if len(admins) != 1 or admins[0][0] != "admin":
        errors.append(f"[管理员] 预期唯一管理员 admin，实际={admins}")
    if students:
        errors.append(f"[学生数据] 不应生成学生账号，实际发现 {len(students)} 个")

    expected_teachers_map = {tid: (t["name"], t["dept"]) for tid, t in teachers.items()}
    if acc_teachers != expected_teachers_map:
        only_in_acc = sorted(set(acc_teachers) - set(expected_teachers_map))
        only_in_cls = sorted(set(expected_teachers_map) - set(acc_teachers))
        errors.append(
            f"[教师账号不一致] 仅账号表={only_in_acc}, 仅教学班表={only_in_cls}"
        )

    # 检查未授课教师
    used_teachers = {cls["teacher_id"] for cls in classes.values()}
    unused_teachers = sorted(set(teachers) - used_teachers)
    if unused_teachers:
        warnings.append(f"[空闲教师] 有教师未分配任何教学班: {unused_teachers}")

    return {
        "ok": len(errors) == 0,
        "summary": {
            "plan_courses": len(plan_courses),
            "public_courses": len(pub_courses),
            "plan_teachers": plan_teacher_count,
            "public_teachers": pub_teacher_count,
            "admins": len(admins),
            "students": len(students),
            "total_classes": len(classes),
            "total_schedules": sum(len(v) for v in slots_by_class.values()),
            "teacher_conflicts": teacher_conflict_count,
            "room_conflicts": room_conflict_count,
            "recommended_required_conflicts": req_conflict_count,
            "public_consistency_errors": pub_consistency_errors,
            "parallel_courses_same_night": same_night_parallel,
            "public_evening_distribution": {f"周{d}": pub_evening_load[d] for d in (1, 2, 3, 4, 5)},
            "credit_fill_check": credit_fill_check,
        },
        "semesters": semester_report,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> None:
    base = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="校验 CourseHUB 第二版模拟教务数据 Excel")
    parser.add_argument("--gis-json", type=Path, default=base / "data" / "gis2024.json")
    parser.add_argument("--classes-xlsx", type=Path, default=base / "data" / "CourseHUB_八学期教学班.xlsx")
    parser.add_argument("--accounts-xlsx", type=Path, default=base / "data" / "CourseHUB_教师及管理员账号.xlsx")
    args = parser.parse_args()

    result = validate(args.gis_json, args.classes_xlsx, args.accounts_xlsx)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
