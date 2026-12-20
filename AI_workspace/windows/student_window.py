"""学生端课程浏览、选退课、课表及学分展示。"""
from functools import partial

from PyQt5 import QtWidgets as QtW
from PyQt5.QtCore import Qt

from ui.generated.ui_student import Ui_StudentWindow
from .common import RoleWindow, append, button, describe, group, icon, setup, tag, time_text
from .demo import CATEGORIES, DAYS, PROGRESS, TERMS

COLORS = [
    ("code", "#3566d8", "#eaf0ff"), ("globe", "#098673", "#dbf6ef"),
    ("math", "#7754ce", "#f1ebff"), ("mountain", "#bd7119", "#fff1da"),
    ("map", "#1685a4", "#e1f6fc"), ("layers", "#c15476", "#ffe8f0"),
]


def course_cell(section, index):
    name, color, bg = COLORS[index % len(COLORS)]
    cell = QtW.QWidget()
    layout = QtW.QHBoxLayout(cell)
    layout.setContentsMargins(8, 0, 0, 0)
    layout.setSpacing(10)
    symbol = QtW.QLabel()
    symbol.setFixedSize(36, 36)
    symbol.setStyleSheet(f"background:{bg};border-radius:10px;")
    symbol.setAlignment(Qt.AlignCenter)
    symbol.setPixmap(icon(name, color).pixmap(22, 22))
    layout.addWidget(symbol)
    labels = QtW.QVBoxLayout()
    labels.setSpacing(2)
    labels.setAlignment(Qt.AlignVCenter)
    title = QtW.QLabel(section.course.name)
    title.setStyleSheet("font-weight:bold;")
    subtitle = QtW.QLabel(f"{section.course.category}  ·  {section.number} 班")
    subtitle.setObjectName("label_sub")
    labels.addWidget(title)
    labels.addWidget(subtitle)
    layout.addLayout(labels, 1)
    cell.setToolTip(describe(section))
    cell.setAttribute(Qt.WA_TransparentForMouseEvents)
    return cell


class StudentWindow(RoleWindow, Ui_StudentWindow):
    def __init__(self, data):
        super().__init__(data, "student", ["courses", "selected", "schedule", "plan", "credits", "profile"])
        self.combo_mode.addItems(["模拟选课", "正式选课"])
        self.combo_mode.currentIndexChanged.connect(self.refresh)
        self.combo_category.addItems(["全部类别", *CATEGORIES])
        self.combo_day.addItems(["全部时间", *DAYS])
        self.combo_status.addItems(["全部状态", "可选", "已选", "不可选"])
        self.combo_plan.addItems(["全部学期", *TERMS])
        self.combo_plan.currentIndexChanged.connect(self.show_plan)
        self.edit_query.addAction(icon("search"), QtW.QLineEdit.LeadingPosition)
        self.edit_query.setClearButtonEnabled(True)
        self.edit_query.textChanged.connect(self.show_courses)
        for combo in (self.combo_category, self.combo_day, self.combo_status):
            combo.currentIndexChanged.connect(self.show_courses)
        self.btn_reset.clicked.connect(self.reset)
        self.btn_preview.clicked.connect(lambda: self.go("schedule"))
        self.table_schedule.itemClicked.connect(self.schedule_details)
        for table in (self.table_courses, self.table_selected):
            table.cellClicked.connect(self.details)
        self.go("courses")

    def column_widths(self):
        if self.width() < 1070:
            return [0, 68, 52, 93, 90, 92, 70]
        return [0, 84, 59, 120, 97, 101, 90]

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.edit_query.setPlaceholderText("课程名、编号或教师" if self.width() < 1010 else "搜索课程名、编号或教师")
        for table in (self.table_courses, self.table_selected):
            if table.columnCount():
                for i, width in enumerate(self.column_widths()):
                    if width:
                        table.setColumnWidth(i, width)

    @property
    def mode(self):
        return self.combo_mode.currentText()

    def summary(self):
        self.picked = self.data.selection(self.mode, self.term)
        credits = sum(s.course.credits for s in self.picked)
        self.stats(("本学期已选", f"{len(self.picked)} 门"), ("已选学分", f"{credits:g}"),
                   ("正式选课", "开放中" if self.data.is_open(self.term) else "未开放"))

    def reset(self):
        self.edit_query.clear()
        for combo in (self.combo_category, self.combo_day, self.combo_status):
            combo.setCurrentIndex(0)

    def matches(self, section):
        course = section.course
        query = self.edit_query.text().strip().casefold()
        if query not in (course.name + course.code + section.teacher).casefold():
            return False
        if self.combo_category.currentIndex() and course.category != self.combo_category.currentText():
            return False
        day = self.combo_day.currentIndex() - 1
        if day >= 0 and all(s[0] != day for s in section.slots):
            return False
        state = self.data.availability(section, self.mode)
        status = state if state in ("可选", "已选") else "不可选"
        return not self.combo_status.currentIndex() or status == self.combo_status.currentText()

    def show_courses(self):
        self.list_classes(self.table_courses, [s for s in self.data.classes
                                             if s.term == self.term and self.matches(s)])

    def show_selected(self):
        self.list_classes(self.table_selected, self.picked)

    def list_classes(self, table, sections):
        self.visible_classes = sections
        setup(table, ["课程信息", "教师", "学分", "上课时间", "已选 / 容量", "状态", "操作"],
              self.column_widths(), 68)
        table.horizontalHeaderItem(0).setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        table.horizontalHeaderItem(0).setText("   课程信息")
        for section in sections:
            state = self.data.availability(section, self.mode)
            chosen = state == "已选"
            if state == "可选":
                status = tag(state, "#087963", "#def6ed")
            elif chosen:
                status = tag(state)
            else:
                status = tag(state, "#ac5512", "#fff1df")
            if chosen or state == "可选":
                action_text = "预选" if self.mode == "模拟选课" else "选课"
                action = button("退选" if chosen else action_text, partial(self.change, section, chosen),
                                "danger" if chosen else "primary")
            else:
                action = button("原因", partial(self.info, section))
            append(table, course_cell(section, self.data.courses.index(section.course)),
                   section.teacher, f"{section.course.credits:g}", time_text(section),
                   f"{section.enrolled} / {section.capacity}", status, group(action))
            if len(section.slots) > 2:
                table.setRowHeight(table.rowCount()-1, len(section.slots)*22+10)
        if sections:
            self.feedback(f"共 {len(sections)} 个教学班    ·    点击课程查看详情和先修要求")
        elif table is self.table_courses:
            self.feedback("未找到匹配课程，请重置筛选条件或切换学期。")
        else:
            self.feedback("本学期暂无已选课程，可前往自主选课添加。")

    def details(self, row, column):
        if column != 6:
            self.info(self.visible_classes[row])

    def info(self, section):
        state = self.data.availability(section, self.mode)
        reason = {"缺少先修": f"尚未通过《{section.course.prerequisite}》。",
                  "已选其他班": "请先退选同一课程的其他教学班。",
                  "未开放": "当前学期未开放正式选课，可切换到模拟选课。",
                  "已满": "该教学班暂无剩余名额。"}.get(state, "")
        QtW.QMessageBox.information(self, "课程详情",
                                   describe(section) + f"\n\n选课状态    {state}\n{reason}")

    def change(self, section, drop):
        if drop:
            reply = QtW.QMessageBox.question(self, "确认退选",
                                            f"从{self.mode}中退选《{section.course.name}》？",
                                            QtW.QMessageBox.Yes | QtW.QMessageBox.No, QtW.QMessageBox.No)
            if reply != QtW.QMessageBox.Yes:
                return
        ok, message = self.data.change_selection(section, self.mode, drop)
        self.refresh()
        self.feedback(message, not ok)

    def show_schedule(self):
        self.timetable(self.picked)

    def show_plan(self):
        setup(self.table_plan, ["课程名称", "类别", "学分", "建议学期", "先修课程"], [0, 100, 66, 110, 0])
        term = self.combo_plan.currentIndex()
        for c in sorted(self.data.courses, key=lambda c: c.term):
            if not term or term == c.term:
                append(self.table_plan, c.name, c.category, f"{c.credits:g}", f"第 {c.term} 学期",
                       c.prerequisite or "无")
        self.feedback(f"培养方案示例  ·  共 {self.table_plan.rowCount()} 门课程")

    def show_credits(self):
        setup(self.table_credits, ["类别", "已获得", "要求", "剩余", "进度", "完成度"],
              [126, 90, 90, 90, 0, 95], 51)
        for category, (earned, target) in zip(CATEGORIES, PROGRESS):
            bar = QtW.QProgressBar()
            bar.setFixedHeight(10)
            bar.setTextVisible(False)
            bar.setValue(round(100 * earned / target))
            append(self.table_credits, category, earned, target, target-earned, group(bar),
                   f"{earned / target:.1%}")
        self.label_credits.setText("学业进度    79.5 / 143 学分")
        self.feedback("已获得学分为示例修读记录，不计入本次预选。")
