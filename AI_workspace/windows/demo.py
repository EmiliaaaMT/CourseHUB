"""仅供 UI 演示的临时数据。联调时由 services 提供数据、授权与规则判定。"""
from dataclasses import dataclass
from datetime import datetime, timedelta

CATEGORIES = ("通识必修", "通识选修", "学科基础", "专业必修", "专业选修", "个性课程")
TERMS = [f"大{'一二三四'[i // 2]}{'上下'[i % 2]} · 第{i + 1}学期" for i in range(8)]
DAYS = ["周" + d for d in "一二三四五六日"]
PROGRESS = [(25, 38), (6, 9), (22.5, 22.5), (18, 44), (6, 23.5), (2, 6)]
ROLES = {"student": "学生", "teacher": "教师", "admin": "管理员"}
ACCOUNTS = {"student": "20240001", "teacher": "T001", "admin": "admin"}


@dataclass
class Course:
    code: str
    name: str
    category: str
    credits: float
    term: int
    prerequisite: str = ""


@dataclass
class Section:
    course: Course
    number: str
    teacher: str
    term: int
    # 每项为星期索引、起始节次、结束节次和教室
    slots: list
    capacity: int = 60
    enrolled: int = 0
    reason: str = ""


class DemoData:
    """三个示例账号共享一次运行期间的界面状态，不连接数据库。"""

    def __init__(self):
        self.users = {
            "20240001": ("林知远", "学生", "地理信息科学 2401"),
            "T001": ("张明远", "教师", "资源与环境工程学院"),
            "admin": ("系统管理员", "管理员", "教务处"),
            "20240002": ("陈可欣", "学生", "地理信息科学 2402"),
            "T002": ("李晴", "教师", "资源与环境工程学院"),
        }
        self.courses = []
        self.classes = []
        self.selected = {"模拟选课": [], "正式选课": []}
        self.windows = {}
        self.open_term = None
        today = datetime.now().replace(second=0, microsecond=0)
        for term in range(1, 9):
            self.windows[term] = (today, today + timedelta(days=7))
        self._examples()

    def _examples(self):
        # 不可选情形为固定的界面示例，用于检查原因提示。
        rows = [
            ("GIS程序设计语言", 3, 3.5, "张明远", 0, 1, 35, "C程序设计基础A", ""),
            ("地理信息系统概论", 3, 3, "李晴", 2, 3, 28, "地图学", ""),
            ("概率论与数理统计B", 2, 3, "陈海", 1, 1, 40, "高等数学A上、线性代数", ""),
            ("自然地理学C", 2, 2, "周琳", 3, 5, 60, "", "已满"),
            ("人文地理学D", 4, 3, "刘澄", 4, 5, 19, "", ""),
            ("物理实验B", 2, 1.5, "许文", 2, 7, 23, "大学物理B", "缺少先修"),
            ("大学英语（三）", 0, 2, "黄榕", 4, 3, 38, "", ""),
            ("地图设计与表达", 5, 2, "赵川", 0, 7, 26, "地图学", ""),
            ("艺术鉴赏", 1, 2, "江文", 1, 9, 45, "", ""),
        ]
        for i, (name, cat, credit, teacher, day, start, count, pre, reason) in enumerate(rows):
            course = Course(str(10104111008 + i), name, CATEGORIES[cat], credit, 3, pre)
            self.courses.append(course)
            slots = [(day, start, start + 1, f"教{DAYS[i % 3][1]} {201 + i}")]
            if i == 0:
                slots.append((3, 3, 4, "教一 201"))
            self.classes.append(Section(course, "01", teacher, 3, slots, 60, count, reason))
        self.classes.append(Section(self.courses[0], "02", "张明远", 3,
                                    [(2, 5, 6, "教二 305")], 50, 36))
        self.selected["模拟选课"] = [self.classes[i] for i in (1, 2, 6)]
        names = {
            1: ["高等数学A上", "C程序设计基础A", "专业导论"],
            2: ["大学物理B", "地图学", "线性代数"],
            4: ["空间分析A", "计量地理学", "遥感原理与应用B"],
            5: ["空间数据库原理", "地理信息系统工程B", "灾害学"],
            6: ["网络GIS", "定量遥感", "自然资源学"],
            7: ["地理大数据分析", "GIS进展与前沿", "地理学方法与创新性思维"],
            8: ["形势与政策"],
        }
        for term, titles in names.items():
            for i, name in enumerate(titles):
                course = Course(f"10104{term}10{i:03}", name, CATEGORIES[0 if term == 8 else 2 + i], 2, term)
                self.courses.append(course)
                self.classes.append(Section(course, "01", rows[i][3], term,
                                            [(i, 1, 2, "教一 201")], 50, 22 + i))

    def selection(self, mode, term):
        return [s for s in self.selected[mode] if s.term == term]

    def availability(self, section, mode):
        if section in self.selected[mode]:
            return "已选"
        if any(s.course == section.course for s in self.selection(mode, section.term)):
            return "已选其他班"
        if mode == "正式选课" and not self.is_open(section.term):
            return "未开放"
        return section.reason or "可选"

    def is_open(self, term):
        start, end = self.windows[term]
        return self.open_term == term and start <= datetime.now() <= end

    def change_selection(self, section, mode, drop):
        if mode == "正式选课" and not self.is_open(section.term):
            return False, "本学期正式选课未开放，请查看管理员设置的时间。"
        if drop:
            self.selected[mode].remove(section)
        elif self.availability(section, mode) == "可选":
            self.selected[mode].append(section)
        else:
            return False, self.availability(section, mode)
        if mode == "正式选课":
            section.enrolled += -1 if drop else 1
        return True, f"已{'退选' if drop else '选择'}《{section.course.name}》 · {section.number} 班"

    def roster(self, section):
        rows = [(f"2024{1000+i}", f"示例学生 {i+1:02}", "地理信息科学 2401")
                for i in range(section.enrolled)]
        if section in self.selected["正式选课"]:
            rows[0] = ("20240001", self.users["20240001"][0], "地理信息科学 2401")
        return rows
