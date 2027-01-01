# -*- coding: utf-8 -*-
"""CourseHUB 第二版模拟教务数据生成脚本。

根据《docs/模拟数据生成规则.md（第二版）》和《docs/interfaces.md》生成两份 Excel：
1. CourseHUB_八学期教学班.xlsx（公共课程、教师、教学班、上课时段）
2. CourseHUB_教师及管理员账号.xlsx（角色、姓名、账号、初始密码、所属学院或部门）

仅依赖 Python 标准库与 openpyxl，不修改数据库、前端界面或其他业务代码。
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

DEFAULT_SEED = 20261221
DEFAULT_PASSWORD = "123456"
ADMIN_ACCOUNT = "admin"
ADMIN_NAME = "系统管理员"
ADMIN_DEPT = "教务处"

REQUIRED_CATEGORIES = {"通识必修", "学科基础", "专业必修"}
PLAN_ELECTIVE_CATEGORY = "专业选修"
TWICE_WEEKLY_COURSES = {"高等数学A上", "高等数学A下", "大学物理B"}

DAYTIME_BLOCKS: List[Tuple[int, int]] = [(1, 2), (3, 4), (5, 6), (7, 8)]
EVENING_BLOCK: Tuple[int, int] = (9, 10)
WEEKDAYS: List[int] = [1, 2, 3, 4, 5]  # Excel 约定：1-5 表示周一至周五

DAYTIME_SLOTS: List[Tuple[int, int, int]] = [
    (day, start, end) for day in WEEKDAYS for (start, end) in DAYTIME_BLOCKS
]

# 20 名培养方案教师的学院配额（合计 20 人）
PLAN_TEACHER_QUOTAS: List[Tuple[str, int]] = [
    ("资源与环境工程学院", 9),
    ("马克思主义学院", 2),
    ("数学与统计学院", 2),
    ("物理与力学学院", 1),
    ("外国语学院", 1),
    ("体育学院", 1),
    ("计算机与人工智能学院", 1),
    ("学生工作部（处）、武装部", 1),
    ("土木工程与建筑学院", 1),
    ("创业学院", 1),
]

# 资源与环境工程学院内部方向分组关键词（用于优先按方向分配教师）
GIS_DIRECTION_GROUPS: List[Tuple[str, Sequence[str]]] = [
    ("GIS核心", ("地图学", "地理信息系统概论", "空间分析", "网络GIS", "资源环境信息系统", "专业导论")),
    ("GIS开发与数据", ("GIS程序设计", "空间数据库", "地理信息系统工程", "JAVA", "地理大数据", "GIS算法与数据结构")),
    ("遥感", ("遥感", "影像城市")),
    ("地理与规划", ("自然地理", "地理科学概论", "人文地理", "经济地理", "地质学", "灾害学", "自然资源", "生态环境规划", "区域分析", "区域资源", "区域调查", "城镇国土")),
    ("测绘与拓展", ("卫星导航", "计量地理", "专业英语", "进展与前沿", "房地产", "CAD")),
]

# 虚拟中文姓名词库（去重后可组合数百个常见合理姓名）
SURNAMES: List[str] = [
    "王", "李", "张", "刘", "陈", "杨", "黄", "赵", "吴", "周",
    "徐", "孙", "马", "朱", "胡", "郭", "何", "林", "高", "罗",
    "郑", "梁", "谢", "宋", "唐", "许", "韩", "邓", "曹", "彭",
    "曾", "肖", "田", "董", "袁", "潘", "于", "蒋", "蔡", "余",
    "杜", "叶", "程", "苏", "魏", "吕", "丁", "任", "沈", "姚",
]
GIVEN_CHARS_1: List[str] = [
    "明", "静", "文", "志", "欣", "嘉", "思", "晨", "雨", "浩",
    "建", "海", "伟", "芳", "慧", "杰", "鹏", "宇", "婷", "凯",
    "俊", "雅", "清", "博", "泽", "安", "乐", "舒", "景", "瑞",
    "承", "致", "立", "德", "修", "敏", "恒", "致", "朗", "睿",
]
GIVEN_CHARS_2: List[str] = [
    "华", "强", "军", "丽", "娟", "涛", "超", "磊", "霞", "萍",
    "峰", "平", "波", "林", "敏", "燕", "辉", "斌", "洁", "雪",
    "轩", "涵", "语", "航", "宁", "然", "萱", "阳", "城", "远",
    "霖", "桐", "汐", "帆", "源", "铭", "越", "澈", "瑾", "瑶",
]

# 白天教室（培养方案课程专用，避免与晚间教室混淆）
DAYTIME_ROOMS: List[str] = [
    f"教一{floor}{room:02d}" for floor in (1, 2, 3) for room in range(1, 6)
] + [
    f"教二{floor}{room:02d}" for floor in (1, 2, 3) for room in range(1, 6)
] + [
    f"鉴三{floor}{room:02d}" for floor in (1, 2) for room in range(1, 6)
]

# 晚间公共选修教室（固定 50 间，每晚各用一次）
EVENING_ROOMS: List[str] = [
    f"博学东{floor}{room:02d}" for floor in (1, 2, 3, 4, 5) for room in range(1, 6)
] + [
    f"博学西{floor}{room:02d}" for floor in (1, 2, 3, 4, 5) for room in range(1, 6)
]

# 工作表与表头定义（严格对齐 docs/interfaces.md）
SHEET_PUBLIC_COURSES = "公共课程"
HEADERS_PUBLIC_COURSES = [
    "课程编号", "课程名称", "课程类别", "原课程归属（2024-2027级）",
    "开课学院", "学分", "总学时", "分类依据", "原表行号",
]

SHEET_TEACHERS = "教师"
HEADERS_TEACHERS = ["教师账号", "姓名", "学院", "教师类别"]

SHEET_CLASSES = "教学班"
HEADERS_CLASSES = ["教学班编号", "课程编号", "课程名称", "学期", "班号", "教师账号", "容量"]

SHEET_SCHEDULES = "上课时段"
HEADERS_SCHEDULES = ["教学班编号", "星期", "开始节次", "结束节次", "教室"]

SHEET_ACCOUNTS = "教师及管理员账号"
HEADERS_ACCOUNTS = ["角色", "姓名", "账号", "初始密码", "所属学院或部门"]


@dataclass(frozen=True)
class PlanCourse:
    course_id: str
    course_name: str
    department: str
    category: str
    credits: float
    total_hours: int
    recommended_semester: int
    prerequisites: Tuple[str, ...]

    @property
    def is_required(self) -> bool:
        return self.category in REQUIRED_CATEGORIES

    @property
    def weekly_sessions(self) -> int:
        return 2 if self.course_name in TWICE_WEEKLY_COURSES else 1


@dataclass(frozen=True)
class PublicCourse:
    course_id: str
    course_name: str
    category: str
    original_group: str
    department: str
    credits: float
    total_hours: int
    basis: str
    source_row: int


@dataclass(frozen=True)
class Teacher:
    teacher_id: str
    name: str
    department: str
    teacher_type: str  # "培养方案教师" or "公共课教师"


@dataclass(frozen=True)
class TeachingClassRow:
    class_id: str
    course_id: str
    course_name: str
    semester: int
    class_number: str
    teacher_id: str
    capacity: int


@dataclass(frozen=True)
class ScheduleRow:
    class_id: str
    weekday: int
    start_period: int
    end_period: int
    classroom: str


def _resolve_default_paths() -> Tuple[Path, Path, Path]:
    base = Path(__file__).resolve().parent.parent
    return (
        base / "data" / "gis2024.json",
        base / "data" / "CourseHUB_全校选修课程清单.xlsx",
        base / "data",
    )


def load_plan_courses(json_path: Path) -> List[PlanCourse]:
    """读取并校验 gis2024.json 中的 68 门培养方案课程。"""
    if not json_path.exists():
        raise FileNotFoundError(f"找不到培养方案源文件: {json_path}")

    with json_path.open("r", encoding="utf-8") as f:
        raw = json.load(f)

    courses: List[PlanCourse] = []
    seen_ids = set()
    for idx, item in enumerate(raw, start=1):
        if len(item) != 8:
            raise ValueError(f"gis2024.json 第 {idx} 项字段数量异常: {item}")
        cid = str(item[0]).strip()
        cname = str(item[1]).strip()
        dept = str(item[2]).strip()
        cat = str(item[3]).strip()
        credits = float(item[4])
        hours = int(item[5])
        rec_sem = int(item[6])
        prereqs = tuple(str(p).strip() for p in item[7])

        if not cid or cid in seen_ids:
            raise ValueError(f"gis2024.json 课程编号为空或重复: {cid}")
        if cat not in REQUIRED_CATEGORIES and cat != PLAN_ELECTIVE_CATEGORY:
            raise ValueError(f"gis2024.json 存在未知课程类别: {cid} -> {cat}")
        if not (1 <= rec_sem <= 8):
            raise ValueError(f"gis2024.json 建议学期超出 1-8 范围: {cid} -> {rec_sem}")

        seen_ids.add(cid)
        courses.append(
            PlanCourse(
                course_id=cid,
                course_name=cname,
                department=dept,
                category=cat,
                credits=credits,
                total_hours=hours,
                recommended_semester=rec_sem,
                prerequisites=prereqs,
            )
        )

    # 校验先修课程均存在且无自环
    for course in courses:
        for pre in course.prerequisites:
            if pre == course.course_id:
                raise ValueError(f"先修关系存在自环: {course.course_id}")
            if pre not in seen_ids:
                raise ValueError(f"先修课程不存在: {course.course_id} -> {pre}")

    courses.sort(key=lambda c: c.course_id)
    return courses


def load_public_courses(xlsx_path: Path) -> List[PublicCourse]:
    """读取并校验全校选修课程清单（200 门公共课）。"""
    if not xlsx_path.exists():
        raise FileNotFoundError(f"找不到公共选修课程源文件: {xlsx_path}")

    wb = load_workbook(xlsx_path, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise ValueError("公共选修课程清单为空")

    header = [str(h).strip() if h is not None else "" for h in rows[0]]
    expected = HEADERS_PUBLIC_COURSES
    if header != expected:
        raise ValueError(f"公共选修课程清单表头不匹配: 实际={header}, 预期={expected}")

    courses: List[PublicCourse] = []
    seen_ids = set()
    for excel_row_no, vals in enumerate(rows[1:], start=2):
        if all(v is None or str(v).strip() == "" for v in vals):
            continue
        cid = str(vals[0]).strip()
        cname = str(vals[1]).strip()
        cat = str(vals[2]).strip()
        orig_group = str(vals[3]).strip()
        dept = str(vals[4]).strip()
        credits = float(vals[5])
        hours = int(vals[6])
        basis = str(vals[7]).strip() if vals[7] is not None else ""
        src_row = int(vals[8])

        if not cid or cid in seen_ids:
            raise ValueError(f"公共选修第 {excel_row_no} 行课程编号为空或重复: {cid}")
        if cat not in {"通识选修课程", "个性课程"}:
            raise ValueError(f"公共选修第 {excel_row_no} 行类别异常: {cid} -> {cat}")

        seen_ids.add(cid)
        courses.append(
            PublicCourse(
                course_id=cid,
                course_name=cname,
                category=cat,
                original_group=orig_group,
                department=dept,
                credits=credits,
                total_hours=hours,
                basis=basis,
                source_row=src_row,
            )
        )

    courses.sort(key=lambda c: c.course_id)
    return courses


def generate_unique_names(count: int, rng: random.Random) -> List[str]:
    """生成指定数量的唯一虚拟中文姓名（混合两字名和三字名）。"""
    names: List[str] = []
    used = set()
    attempts = 0
    while len(names) < count:
        attempts += 1
        if attempts > count * 200:
            raise RuntimeError("生成唯一虚拟中文姓名失败：词库不足")
        surname = rng.choice(SURNAMES)
        if rng.random() < 0.42:
            name = surname + rng.choice(GIVEN_CHARS_1)
        else:
            c1 = rng.choice(GIVEN_CHARS_1)
            c2 = rng.choice(GIVEN_CHARS_2)
            if c1 == c2:
                continue
            name = surname + c1 + c2
        if name not in used:
            used.add(name)
            names.append(name)
    return names


def generate_teachers(
    public_courses: Sequence[PublicCourse],
    rng: random.Random,
    public_teacher_count: int = 50,
) -> Tuple[List[Teacher], List[Teacher]]:
    """生成 20 名培养方案教师与 50 名公共课教师。"""
    total_plan = sum(q for _, q in PLAN_TEACHER_QUOTAS)
    if total_plan != 20:
        raise ValueError(f"培养方案教师总数必须为 20，当前为 {total_plan}")
    if public_teacher_count < 50:
        raise ValueError(f"公共课教师总数至少为 50，当前为 {public_teacher_count}")

    names = generate_unique_names(total_plan + public_teacher_count, rng)
    idx = 0

    plan_teachers: List[Teacher] = []
    for dept, quota in PLAN_TEACHER_QUOTAS:
        for _ in range(quota):
            plan_teachers.append(
                Teacher(
                    teacher_id=f"T{idx + 1:03d}",
                    name=names[idx],
                    department=dept,
                    teacher_type="培养方案教师",
                )
            )
            idx += 1

    # 按公共课开课学院分布分配 50 名公共课教师学院，保证各学院覆盖合理
    dept_counts = Counter(c.department for c in public_courses)
    ordered_depts = sorted(dept_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    public_depts: List[str] = []
    # 先保证课程数 >= 3 的学院至少有 1 名教师，剩余按比例分配
    total_pub_courses = len(public_courses)
    for dept, cnt in ordered_depts:
        share = max(1, round(public_teacher_count * cnt / total_pub_courses)) if cnt >= 3 else 0
        public_depts.extend([dept] * share)
    if len(public_depts) > public_teacher_count:
        public_depts = public_depts[:public_teacher_count]
    i = 0
    while len(public_depts) < public_teacher_count:
        public_depts.append(ordered_depts[i % len(ordered_depts)][0])
        i += 1
    public_depts.sort()

    public_teachers: List[Teacher] = []
    for dept in public_depts:
        public_teachers.append(
            Teacher(
                teacher_id=f"T{idx + 1:03d}",
                name=names[idx],
                department=dept,
                teacher_type="公共课教师",
            )
        )
        idx += 1

    return plan_teachers, public_teachers


def _direction_index(course_name: str) -> int:
    for gi, (_, keywords) in enumerate(GIS_DIRECTION_GROUPS):
        if any(kw in course_name for kw in keywords):
            return gi
    return len(GIS_DIRECTION_GROUPS) - 1


def assign_plan_course_teachers(
    plan_courses: Sequence[PlanCourse],
    plan_teachers: Sequence[Teacher],
) -> Dict[str, str]:
    """将 68 门培养方案课程稳定分配给对应的 20 名培养方案教师。"""
    teachers_by_dept: Dict[str, List[Teacher]] = defaultdict(list)
    for t in plan_teachers:
        teachers_by_dept[t.department].append(t)

    # 资源与环境工程学院（9 名教师）按 5 个课程方向分组分配
    env_dept = "资源与环境工程学院"
    env_teachers = teachers_by_dept[env_dept]
    group_teacher_slices: List[List[Teacher]] = [
        env_teachers[0:2],  # GIS核心: 2人
        env_teachers[2:4],  # GIS开发与数据: 2人
        env_teachers[4:5],  # 遥感: 1人
        env_teachers[5:8],  # 地理与规划: 3人
        env_teachers[8:9],  # 测绘与拓展: 1人
    ]
    group_load = Counter()
    teacher_load = Counter()

    mapping: Dict[str, str] = {}
    for course in plan_courses:
        if course.department == env_dept:
            gi = _direction_index(course.course_name)
            candidates = group_teacher_slices[gi]
            chosen = min(candidates, key=lambda t: (teacher_load[t.teacher_id], t.teacher_id))
            group_load[gi] += 1
        else:
            candidates = teachers_by_dept[course.department]
            chosen = min(candidates, key=lambda t: (teacher_load[t.teacher_id], t.teacher_id))
        mapping[course.course_id] = chosen.teacher_id
        teacher_load[chosen.teacher_id] += 1

    return mapping


def _find_daytime_slot_and_room(
    candidate_slots: Sequence[Tuple[int, int, int]],
    teacher_id: str,
    teacher_busy: Dict[str, set],
    room_busy: Dict[str, set],
    slot_load: Counter,
    avoid_days: Optional[set] = None,
    avoid_slots: Optional[set] = None,
    rng: Optional[random.Random] = None,
) -> Optional[Tuple[Tuple[int, int, int], str]]:
    """在候选白天时段中挑选无教师/教室冲突的（时段, 教室）。"""
    avoid_days = avoid_days or set()
    avoid_slots = avoid_slots or set()

    filtered = [
        s for s in candidate_slots
        if s[0] not in avoid_days and s not in teacher_busy[teacher_id]
    ]
    if not filtered:
        return None

    # 优先选不与 avoid_slots 重叠的时段，其次选当前负载最低的时段
    if rng is not None:
        tie_order = {s: rng.random() for s in filtered}
    else:
        tie_order = {s: 0.0 for s in filtered}

    ordered = sorted(
        filtered,
        key=lambda s: (
            1 if s in avoid_slots else 0,
            slot_load[s],
            tie_order[s],
        ),
    )

    for slot in ordered:
        for room in DAYTIME_ROOMS:
            if slot not in room_busy[room]:
                return slot, room
    return None


def schedule_plan_classes(
    plan_courses: Sequence[PlanCourse],
    course_teacher_map: Dict[str, str],
    rng: random.Random,
) -> Tuple[List[TeachingClassRow], List[ScheduleRow]]:
    """排出八学期共 196 个培养方案教学班和 208 条上课时段。"""
    class_rows: List[TeachingClassRow] = []
    schedule_rows: List[ScheduleRow] = []

    for sem in range(1, 9):
        # 周期开课：从建议学期 S 开始，在 S, S+2, S+4... 最晚到第 8 学期
        offered = [
            c for c in plan_courses
            if c.recommended_semester <= sem and (sem - c.recommended_semester) % 2 == 0
        ]

        phase1_rec_req = sorted(
            [c for c in offered if c.recommended_semester == sem and c.is_required],
            key=lambda c: (-c.weekly_sessions, c.course_id),
        )
        phase2_retake_req = sorted(
            [c for c in offered if c.recommended_semester < sem and c.is_required],
            key=lambda c: (-c.weekly_sessions, c.recommended_semester, c.course_id),
        )
        phase3_electives = sorted(
            [c for c in offered if not c.is_required],
            key=lambda c: (0 if c.recommended_semester == sem else 1, c.recommended_semester, c.course_id),
        )

        teacher_busy: Dict[str, set] = defaultdict(set)
        room_busy: Dict[str, set] = defaultdict(set)
        slot_load: Counter = Counter()
        phase1_used_slots: set = set()
        # 同一学期内先固定各课程容量（顺序稳定）
        sem_courses_ordered = phase1_rec_req + phase2_retake_req + phase3_electives

        for phase_idx, group in enumerate((phase1_rec_req, phase2_retake_req, phase3_electives), start=1):
            for course in group:
                teacher_id = course_teacher_map[course.course_id]
                class_num = "01"
                class_id = f"{course.course_id}-S{sem}-{class_num}"
                cap = rng.randint(30, 60) if course.is_required else rng.randint(15, 40)

                chosen_entries: List[Tuple[Tuple[int, int, int], str]] = []
                used_days: set = set()

                for session_no in range(course.weekly_sessions):
                    if phase_idx == 1:
                        # 推荐必修：严禁与本学期其他推荐必修时间重叠
                        avail = [s for s in DAYTIME_SLOTS if s not in phase1_used_slots]
                        if session_no == 1 and used_days:
                            # 第二次课优先隔一天（例如周一+周三、周二+周四）
                            first_day = next(iter(used_days))
                            spaced = [s for s in avail if abs(s[0] - first_day) >= 2]
                            candidate_pool = spaced if spaced else avail
                        else:
                            candidate_pool = avail
                        result = _find_daytime_slot_and_room(
                            candidate_pool, teacher_id, teacher_busy, room_busy, slot_load,
                            avoid_days=used_days, avoid_slots=set(), rng=rng,
                        )
                        if result is None and session_no == 1:
                            result = _find_daytime_slot_and_room(
                                avail, teacher_id, teacher_busy, room_busy, slot_load,
                                avoid_days=used_days, avoid_slots=set(), rng=rng,
                            )
                    else:
                        # 补修与专业选修：优先避开推荐必修占用的时段
                        result = _find_daytime_slot_and_room(
                            DAYTIME_SLOTS, teacher_id, teacher_busy, room_busy, slot_load,
                            avoid_days=used_days, avoid_slots=phase1_used_slots, rng=rng,
                        )

                    if result is None:
                        raise RuntimeError(
                            f"无法排入教学班: 学期={sem}, 课程={course.course_id}({course.course_name}), "
                            f"班号={class_num}, 教师={teacher_id}, 第{session_no + 1}次课无可用时段或教室"
                        )

                    slot, room = result
                    teacher_busy[teacher_id].add(slot)
                    room_busy[room].add(slot)
                    slot_load[slot] += 1
                    used_days.add(slot[0])
                    if phase_idx == 1:
                        phase1_used_slots.add(slot)
                    chosen_entries.append((slot, room))

                class_rows.append(
                    TeachingClassRow(
                        class_id=class_id,
                        course_id=course.course_id,
                        course_name=course.course_name,
                        semester=sem,
                        class_number=class_num,
                        teacher_id=teacher_id,
                        capacity=cap,
                    )
                )
                for slot, room in sorted(chosen_entries, key=lambda x: x[0]):
                    schedule_rows.append(
                        ScheduleRow(
                            class_id=class_id,
                            weekday=slot[0],
                            start_period=slot[1],
                            end_period=slot[2],
                            classroom=room,
                        )
                    )

        # 断言确保未遗漏任何课程
        assert len(sem_courses_ordered) == len(offered)

    # 输出稳定排序
    class_rows.sort(key=lambda r: (r.semester, r.course_id, r.class_number))
    schedule_rows.sort(key=lambda r: (r.class_id, r.weekday, r.start_period))
    return class_rows, schedule_rows


def build_public_template_schedule(
    public_courses: Sequence[PublicCourse],
    public_teachers: Sequence[Teacher],
    rng: random.Random,
) -> List[Tuple[PublicCourse, str, str, int, str, int]]:
    """生成公共选修课固定单学期班表（250 班，周一至周五每晚恰好 50 班）。

    返回元素: (course, class_number, teacher_id, weekday, classroom, capacity)
    """
    if len(public_courses) != 200:
        raise ValueError(f"公共选修课程数量预期为 200，当前为 {len(public_courses)}")
    if len(public_teachers) < 50:
        raise ValueError(f"公共课教师数量至少为 50，当前为 {len(public_teachers)}")
    if len(EVENING_ROOMS) < 50:
        raise ValueError(f"晚间教室数量至少为 50，当前为 {len(EVENING_ROOMS)}")

    # 随机选定 50 门开 2 个班，其余 150 门开 1 个班
    course_ids = [c.course_id for c in public_courses]
    double_ids = set(rng.sample(course_ids, 50))
    course_by_id = {c.course_id: c for c in public_courses}

    # 为 5 天分配恰好各 50 个班，且 50 门双班课程的两个平行班排在不同晚上
    day_buckets: Dict[int, List[Tuple[PublicCourse, str]]] = {d: [] for d in WEEKDAYS}
    double_courses = [course_by_id[cid] for cid in sorted(double_ids)]
    single_courses = [c for c in public_courses if c.course_id not in double_ids]
    rng.shuffle(double_courses)
    rng.shuffle(single_courses)

    # 先放双班课程：每门选当前人数最少的两个不同晚上
    for course in double_courses:
        ranked_days = sorted(WEEKDAYS, key=lambda d: (len(day_buckets[d]), rng.random()))
        d1, d2 = ranked_days[0], ranked_days[1]
        day_buckets[d1].append((course, "01"))
        day_buckets[d2].append((course, "02"))

    # 再放单班课程：填入尚未满 50 个班的晚上
    for course in single_courses:
        open_days = [d for d in WEEKDAYS if len(day_buckets[d]) < 50]
        if not open_days:
            raise RuntimeError("公共课晚间名额分配异常：无法满足每晚 50 个班")
        chosen_day = min(open_days, key=lambda d: (len(day_buckets[d]), rng.random()))
        day_buckets[chosen_day].append((course, "01"))

    for d in WEEKDAYS:
        if len(day_buckets[d]) != 50:
            raise RuntimeError(f"周{d} 晚间公共班数量不是 50，实际={len(day_buckets[d])}")

    # 为每个晚上分别分配互不重复的教师（优先同学院）和互不重复的教室
    template: List[Tuple[PublicCourse, str, str, int, str, int]] = []
    # 先确定容量，保证同课程各班按稳定顺序生成
    cap_map: Dict[Tuple[str, str], int] = {}
    for c in public_courses:
        nums = ("01", "02") if c.course_id in double_ids else ("01",)
        for num in nums:
            cap_map[(c.course_id, num)] = rng.randint(15, 40)

    for d in WEEKDAYS:
        items = sorted(day_buckets[d], key=lambda x: (x[0].department, x[0].course_id, x[1]))
        free_teachers = list(public_teachers)
        rng.shuffle(free_teachers)

        # 按学院匹配分配教师（二分思想：先满足同学院，剩余顺序配对）
        dept_free: Dict[str, List[Teacher]] = defaultdict(list)
        for t in free_teachers:
            dept_free[t.department].append(t)

        assigned_teacher: Dict[int, Teacher] = {}
        unmatched_indices: List[int] = []
        for idx, (course, _) in enumerate(items):
            if dept_free[course.department]:
                assigned_teacher[idx] = dept_free[course.department].pop()
            else:
                unmatched_indices.append(idx)

        remaining_teachers: List[Teacher] = []
        for lst in dept_free.values():
            remaining_teachers.extend(lst)
        rng.shuffle(remaining_teachers)
        for idx, t in zip(unmatched_indices, remaining_teachers):
            assigned_teacher[idx] = t

        rooms_today = EVENING_ROOMS[:50]
        rng.shuffle(rooms_today)

        for idx, (course, class_num) in enumerate(items):
            teacher = assigned_teacher[idx]
            room = rooms_today[idx]
            cap = cap_map[(course.course_id, class_num)]
            template.append((course, class_num, teacher.teacher_id, d, room, cap))

    template.sort(key=lambda x: (x[0].course_id, x[1]))
    return template


def expand_public_classes(
    template: Sequence[Tuple[PublicCourse, str, str, int, str, int]],
) -> Tuple[List[TeachingClassRow], List[ScheduleRow]]:
    """将公共课固定周课表展开至 8 个学期（共 2,000 个教学班、2,000 条时段）。"""
    class_rows: List[TeachingClassRow] = []
    schedule_rows: List[ScheduleRow] = []
    for sem in range(1, 9):
        for course, class_num, teacher_id, weekday, room, cap in template:
            class_id = f"{course.course_id}-S{sem}-{class_num}"
            class_rows.append(
                TeachingClassRow(
                    class_id=class_id,
                    course_id=course.course_id,
                    course_name=course.course_name,
                    semester=sem,
                    class_number=class_num,
                    teacher_id=teacher_id,
                    capacity=cap,
                )
            )
            schedule_rows.append(
                ScheduleRow(
                    class_id=class_id,
                    weekday=weekday,
                    start_period=EVENING_BLOCK[0],
                    end_period=EVENING_BLOCK[1],
                    classroom=room,
                )
            )
    return class_rows, schedule_rows


def _style_sheet(ws, headers: Sequence[str], text_cols: Sequence[int]) -> None:
    """统一工作表格式：表头加粗底色、冻结首行、文本列格式防丢前导零、自适应列宽。"""
    header_fill = PatternFill(start_color="D9E6F2", end_color="D9E6F2", fill_type="solid")
    header_font = Font(bold=True, color="1F2D3D")
    center = Alignment(horizontal="center", vertical="center")
    left = Alignment(horizontal="left", vertical="center")

    for col_idx, _ in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center

    text_col_set = set(text_cols)
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(headers)):
        for col_idx, cell in enumerate(row, start=1):
            if col_idx in text_col_set and cell.value is not None:
                cell.value = str(cell.value)
                cell.number_format = "@"
                cell.alignment = left

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"

    for col_idx, header in enumerate(headers, start=1):
        max_len = sum(2 if ord(ch) > 127 else 1 for ch in str(header))
        sample_rows = min(ws.max_row, 250)
        for row_idx in range(2, sample_rows + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is None:
                continue
            disp = sum(2 if ord(ch) > 127 else 1 for ch in str(val))
            if disp > max_len:
                max_len = disp
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 3, 10), 46)


def write_teaching_classes_workbook(
    out_path: Path,
    public_courses: Sequence[PublicCourse],
    all_teachers: Sequence[Teacher],
    class_rows: Sequence[TeachingClassRow],
    schedule_rows: Sequence[ScheduleRow],
) -> None:
    """输出 CourseHUB_八学期教学班.xlsx。"""
    wb = Workbook()

    # 1. 公共课程
    ws_pub = wb.active
    ws_pub.title = SHEET_PUBLIC_COURSES
    ws_pub.append(HEADERS_PUBLIC_COURSES)
    for c in public_courses:
        credits_val = int(c.credits) if c.credits.is_integer() else c.credits
        ws_pub.append([
            c.course_id, c.course_name, c.category, c.original_group,
            c.department, credits_val, c.total_hours, c.basis, c.source_row,
        ])
    _style_sheet(ws_pub, HEADERS_PUBLIC_COURSES, text_cols=(1,))

    # 2. 教师
    ws_t = wb.create_sheet(SHEET_TEACHERS)
    ws_t.append(HEADERS_TEACHERS)
    for t in all_teachers:
        ws_t.append([t.teacher_id, t.name, t.department, t.teacher_type])
    _style_sheet(ws_t, HEADERS_TEACHERS, text_cols=(1,))

    # 3. 教学班
    ws_c = wb.create_sheet(SHEET_CLASSES)
    ws_c.append(HEADERS_CLASSES)
    for r in class_rows:
        ws_c.append([
            r.class_id, r.course_id, r.course_name, r.semester,
            r.class_number, r.teacher_id, r.capacity,
        ])
    _style_sheet(ws_c, HEADERS_CLASSES, text_cols=(1, 2, 5, 6))

    # 4. 上课时段
    ws_s = wb.create_sheet(SHEET_SCHEDULES)
    ws_s.append(HEADERS_SCHEDULES)
    for r in schedule_rows:
        ws_s.append([r.class_id, r.weekday, r.start_period, r.end_period, r.classroom])
    _style_sheet(ws_s, HEADERS_SCHEDULES, text_cols=(1,))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)


def write_accounts_workbook(
    out_path: Path,
    all_teachers: Sequence[Teacher],
) -> None:
    """输出 CourseHUB_教师及管理员账号.xlsx（不生成学生数据）。"""
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_ACCOUNTS
    ws.append(HEADERS_ACCOUNTS)

    # 唯一管理员
    ws.append(["管理员", ADMIN_NAME, ADMIN_ACCOUNT, DEFAULT_PASSWORD, ADMIN_DEPT])

    # 全部教师（与“教师”工作表严格一致）
    for t in all_teachers:
        ws.append(["教师", t.name, t.teacher_id, DEFAULT_PASSWORD, t.department])

    _style_sheet(ws, HEADERS_ACCOUNTS, text_cols=(3, 4))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)


def generate_all(
    gis_json_path: Path,
    electives_xlsx_path: Path,
    out_dir: Path,
    seed: int = DEFAULT_SEED,
    public_teacher_count: int = 50,
) -> Dict[str, object]:
    """执行完整生成流程并返回统计摘要。"""
    rng = random.Random(seed)
    plan_courses = load_plan_courses(gis_json_path)
    public_courses = load_public_courses(electives_xlsx_path)

    plan_teachers, public_teachers = generate_teachers(
        public_courses, rng, public_teacher_count=public_teacher_count
    )
    all_teachers = plan_teachers + public_teachers

    course_teacher_map = assign_plan_course_teachers(plan_courses, plan_teachers)
    plan_classes, plan_schedules = schedule_plan_classes(plan_courses, course_teacher_map, rng)

    public_template = build_public_template_schedule(public_courses, public_teachers, rng)
    public_classes, public_schedules = expand_public_classes(public_template)

    all_classes = sorted(plan_classes + public_classes, key=lambda r: (r.semester, r.course_id, r.class_number))
    all_schedules = sorted(plan_schedules + public_schedules, key=lambda r: (r.class_id, r.weekday, r.start_period))

    classes_out = out_dir / "CourseHUB_八学期教学班.xlsx"
    accounts_out = out_dir / "CourseHUB_教师及管理员账号.xlsx"

    write_teaching_classes_workbook(classes_out, public_courses, all_teachers, all_classes, all_schedules)
    write_accounts_workbook(accounts_out, all_teachers)

    double_count = len({c.course_id for c, num, *_ in public_template if num == "02"})
    return {
        "seed": seed,
        "plan_courses": len(plan_courses),
        "public_courses": len(public_courses),
        "plan_teachers": len(plan_teachers),
        "public_teachers": len(public_teachers),
        "admin_count": 1,
        "student_count": 0,
        "public_double_courses": double_count,
        "plan_classes": len(plan_classes),
        "public_classes": len(public_classes),
        "total_classes": len(all_classes),
        "total_schedules": len(all_schedules),
        "classes_xlsx": str(classes_out),
        "accounts_xlsx": str(accounts_out),
    }


def main() -> None:
    default_gis, default_elec, default_out = _resolve_default_paths()
    parser = argparse.ArgumentParser(description="生成 CourseHUB 第二版模拟教务数据 Excel")
    parser.add_argument("--gis-json", type=Path, default=default_gis, help="gis2024.json 路径")
    parser.add_argument("--electives-xlsx", type=Path, default=default_elec, help="全校选修课程清单路径")
    parser.add_argument("--out-dir", type=Path, default=default_out, help="输出目录")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="固定随机种子")
    parser.add_argument("--public-teachers", type=int, default=50, help="公共课教师人数（>=50）")
    args = parser.parse_args()

    summary = generate_all(
        gis_json_path=args.gis_json,
        electives_xlsx_path=args.electives_xlsx,
        out_dir=args.out_dir,
        seed=args.seed,
        public_teacher_count=args.public_teachers,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
