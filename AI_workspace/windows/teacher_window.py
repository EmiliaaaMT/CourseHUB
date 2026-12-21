"""教师端教学班编辑和学生名单。"""
from functools import partial

from PyQt5 import QtWidgets as QtW

from ui.generated.ui_teacher import Ui_TeacherWindow
from .common import RoleWindow, append, button, fit_screen, group, setup, time_text
from .constants import DAYS


class ClassDialog(QtW.QDialog):
    """同一个教学班可按周添加多段时间和地点。"""

    def __init__(self, parent, section):
        super().__init__(parent)
        self.setWindowTitle("修改教学班" if section else "新建教学班")
        self.setMinimumWidth(540)
        layout = QtW.QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        fit_screen(self, 610, 430)
        form = QtW.QFormLayout()
        self.course = QtW.QComboBox()
        for c in parent.data.courses:
            self.course.addItem(f"{c.name} · {c.code}", c)
        self.number = QtW.QLineEdit("01")
        self.capacity = QtW.QSpinBox()
        self.capacity.setRange(1, 999)
        self.capacity.setValue(60)
        if section:
            self.course.setCurrentIndex(parent.data.courses.index(section.course))
            self.course.setEnabled(False)
            self.number.setText(section.number)
            self.capacity.setMinimum(max(1, section.enrolled))
            self.capacity.setValue(section.capacity)
        form.addRow("课程", self.course)
        form.addRow("班号", self.number)
        form.addRow("人数上限", self.capacity)
        layout.addLayout(form)
        layout.addWidget(QtW.QLabel("每周上课时间和地点"))
        self.rows = []
        slots = QtW.QWidget()
        self.times = QtW.QVBoxLayout(slots)
        self.times.setContentsMargins(0, 0, 0, 0)
        self.times.setSizeConstraint(QtW.QLayout.SetMinAndMaxSize)
        self.slot_scroll = QtW.QScrollArea()
        self.slot_scroll.setWidgetResizable(True)
        self.slot_scroll.setFrameShape(QtW.QFrame.NoFrame)
        self.slot_scroll.setWidget(slots)
        layout.addWidget(self.slot_scroll, 1)
        for slot in section.slots if section else [(0, 1, 2, "")]:
            self.add_slot(*slot)
        layout.addWidget(button("＋ 添加时段", lambda: self.add_slot(0, 1, 2, "")))
        self.error = QtW.QLabel()
        self.error.setObjectName("label_error")
        layout.addWidget(self.error)
        layout.addWidget(group(button("取消", self.reject), button("保存教学班", self.save, "primary")))

    def add_slot(self, day, start, end, room):
        weekday = QtW.QComboBox()
        weekday.addItems(DAYS)
        weekday.setCurrentIndex(day)
        first, last = QtW.QSpinBox(), QtW.QSpinBox()
        for box, value in ((first, start), (last, end)):
            box.setRange(1, 12)
            box.setValue(value)
        location = QtW.QLineEdit(room)
        location.setPlaceholderText("教室")
        delete = button("移除", lambda: self.remove_slot(row), "danger")
        container = group(weekday, first, QtW.QLabel("至"), last, location, delete)
        row = (container, weekday, first, last, location)
        self.rows.append(row)
        self.times.addWidget(container)
        self.slot_scroll.ensureWidgetVisible(container)

    def remove_slot(self, row):
        if len(self.rows) > 1:
            self.rows.remove(row)
            row[0].deleteLater()
        else:
            self.error.setText("请至少保留一个上课时段。")

    def save(self):
        self.slots = [(day.currentIndex(), start.value(), end.value(), room.text().strip())
                      for _, day, start, end, room in self.rows]
        if not self.number.text().strip() or any(a > b or not room for _, a, b, room in self.slots):
            self.error.setText("请填写班号、教室，并检查节次顺序。")
            return
        self.accept()


class TeacherWindow(RoleWindow, Ui_TeacherWindow):
    def __init__(self, data):
        super().__init__(data, "teacher", ["classes", "schedule", "roster", "profile"])
        self.btn_create.clicked.connect(lambda: self.edit(None))
        self.combo_roster.currentIndexChanged.connect(self.fill_roster)
        self.table_schedule.itemClicked.connect(self.schedule_details)
        self.go("classes")

    def summary(self):
        self.sections = [s for s in self.data.classes if s.term == self.term and s.teacher_id == self.data.teacher_id]
        self.stats(("授课课程", f"{len({s.course.code for s in self.sections})} 门"),
                   ("教学班", f"{len(self.sections)} 个"),
                   ("选课人次", sum(s.enrolled for s in self.sections)))

    def show_classes(self):
        setup(self.table_classes, ["课程名称", "班号", "上课时间", "地点", "已选 / 容量", "操作"],
              [0, 58, 120, 109, 100, 150], 68)
        for section in self.sections:
            actions = group(button("编辑", partial(self.edit, section)),
                            button("名单", partial(self.view_roster, section)))
            append(self.table_classes, section.course.name, section.number, time_text(section),
                   "\n".join(s[3] for s in section.slots),
                   f"{section.enrolled} / {section.capacity}", actions)
            if len(section.slots) > 2:
                self.table_classes.setRowHeight(self.table_classes.rowCount()-1, len(section.slots)*22+10)
        self.feedback("可添加多个每周授课时段。" if self.sections else "本学期暂无教学班。")

    def edit(self, section):
        if section is None:
            self.data.reload()  # 包含管理员在登录后导入的课程
        dialog = ClassDialog(self, section)
        if dialog.exec_():
            args = dialog.number.text().strip(),dialog.capacity.value(),dialog.slots
            if section:
                ok,msg = self.data.teaching.update_teaching_class(section.class_id,*args)
            else:
                ok,msg,_ = self.data.teaching.create_teaching_class(
                    dialog.course.currentData().code,self.data.teacher_id,self.term,*args)
            self.data.reload()
            self.refresh()
            self.feedback(msg,not ok)
        dialog.deleteLater()

    def show_schedule(self):
        self.timetable(self.sections)

    def view_roster(self, section):
        self.go("roster")
        self.combo_roster.setCurrentIndex(self.sections.index(section))

    def show_roster(self):
        self.combo_roster.blockSignals(True)
        self.combo_roster.clear()
        self.combo_roster.addItems([f"{s.course.name} · {s.number} 班" for s in self.sections])
        self.combo_roster.blockSignals(False)
        self.fill_roster()

    def fill_roster(self):
        setup(self.table_roster, ["学号", "姓名", "专业班级"], [0, 0, 0], 46)
        index = self.combo_roster.currentIndex()
        if index >= 0:
            for row in self.data.roster(self.sections[index]):
                append(self.table_roster, *row)
        self.feedback(f"共 {self.table_roster.rowCount()} 名学生")
