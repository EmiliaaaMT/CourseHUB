"""管理员页面。维护用户、课程和选课窗口。"""
from datetime import datetime
from functools import partial
from pathlib import Path

from PyQt5 import QtWidgets as QtW
from PyQt5.QtCore import Qt

from ui.generated.ui_admin import Ui_AdminWindow
from .common import RoleWindow, append, button, group, icon, setup, tag
from .constants import CATEGORIES, ROLES, TERMS


class RecordDialog(QtW.QDialog):
    """共用基本资料表单，编号已存在时只读。"""

    def __init__(self, parent, title, fields, values, editing):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        form = QtW.QFormLayout(self)
        form.setContentsMargins(24, 24, 24, 24)
        form.setSpacing(12)
        self.inputs = []
        for (name, options), value in zip(fields, values):
            if options:
                field = QtW.QComboBox()
                field.addItems(options)
                field.setCurrentText(value)
            elif name == "学分":
                field = QtW.QDoubleSpinBox()
                field.setRange(0, 99)
                field.setSingleStep(0.5)
                field.setValue(value)
            else:
                field = QtW.QLineEdit(value)
            self.inputs.append(field)
            form.addRow(name, field)
        self.inputs[0].setEnabled(not editing)
        self.error = QtW.QLabel()
        self.error.setObjectName("label_error")
        form.addRow(self.error)
        self.actions = group(button("取消", self.reject), button("保存", self.save, "primary"))
        form.addRow(self.actions)

    def save(self):
        self.values = []
        for field in self.inputs:
            if isinstance(field, QtW.QComboBox):
                value = field.currentText()
            elif isinstance(field, QtW.QDoubleSpinBox):
                value = field.value()
            else:
                value = field.text().strip()
            self.values.append(value)
        if "" in self.values[:4]:
            self.error.setText("请填写完整资料。")
            return
        self.accept()


class AdminWindow(RoleWindow, Ui_AdminWindow):
    def __init__(self, data):
        super().__init__(data, "admin", ["users", "catalog", "terms", "upload", "profile"])
        self.combo_role.addItems(["全部身份", *ROLES.values()])
        self.combo_category.addItems(["全部类别", *CATEGORIES])
        self.combo_source.addItem("全校公共选修")
        self.label_notice.setText("仅导入全校选修课程清单。相同编号更新，错误行跳过。")
        self.file = None
        self.layout_upload.addWidget(button("确认导入",self.do_import,"primary"))
        for edit in (self.edit_users, self.edit_catalog):
            edit.addAction(icon("search"), QtW.QLineEdit.LeadingPosition)
            edit.setClearButtonEnabled(True)
        self.edit_users.textChanged.connect(self.show_users)
        self.edit_catalog.textChanged.connect(self.show_catalog)
        self.combo_role.currentIndexChanged.connect(self.show_users)
        self.combo_category.currentIndexChanged.connect(self.show_catalog)
        self.btn_add_user.clicked.connect(lambda: self.edit_user(None))
        self.btn_add_course.clicked.connect(lambda: self.edit_course(None))
        self.btn_browse.clicked.connect(self.browse)
        for field in (self.date_start, self.date_end):
            field.setDisplayFormat("yyyy-MM-dd HH:mm")
            field.setCalendarPopup(True)
            field.setMinimumWidth(219)
        self.layout_dates.setStretch(1, 1)
        self.layout_dates.setStretch(3, 1)
        self.btn_save.clicked.connect(self.save_dates)
        self.btn_switch.clicked.connect(self.toggle)
        self.go("users")

    def result(self, result):
        ok,msg = result
        self.data.reload()
        self.refresh()
        self.feedback(msg,not ok)

    def do_import(self):
        if not self.file:
            self.feedback("请先选择清单",True)
            return
        r = self.data.admin.import_electives(self.file)
        self.data.reload()
        msg = "新增 {inserted}，更新 {updated}，失败 {failed}".format(**r)
        self.feedback(msg,bool(r["errors"]))
        box = QtW.QMessageBox(self)
        box.setText(msg)
        if r["errors"]:
            box.setDetailedText(chr(10).join(r["errors"]))
        box.exec_()

    def checklist(self, dialog, label, checked, exclude=None):
        search = QtW.QLineEdit()
        search.setPlaceholderText("按课程编号或名称搜索")
        items = QtW.QListWidget()
        items.setMinimumHeight(155)
        for c in self.data.courses:
            if c.code == exclude:
                continue
            item = QtW.QListWidgetItem(f"{c.code}  {c.name}",items)
            item.setData(Qt.UserRole,c.code)
            item.setCheckState(Qt.Checked if c.code in checked else Qt.Unchecked)
        def filter_items(text):
            for i in range(items.count()):
                item = items.item(i)
                item.setHidden(text.casefold() not in item.text().casefold())
        search.textChanged.connect(filter_items)
        dialog.layout().addRow(label,search)
        dialog.layout().addRow(items)
        # 保持操作按钮位于筛选列表下方。
        form = dialog.layout()
        for widget in (dialog.error,dialog.actions):
            form.takeRow(widget)
            form.addRow(widget)
        def chosen():
            return [items.item(i).data(Qt.UserRole) for i in range(items.count())
                    if items.item(i).checkState()==Qt.Checked]
        return chosen,search,items

    def remove(self, code):
        if QtW.QMessageBox.question(self,"删除用户",f"确认删除 {code} 和关联的学生记录？",
                QtW.QMessageBox.Yes|QtW.QMessageBox.No,QtW.QMessageBox.No)==QtW.QMessageBox.Yes:
            self.result(self.data.admin.delete_user(code))

    def summary(self):
        self.stats(("用户总数", len(self.data.users)), ("课程总数", len(self.data.courses)),
                   ("正式选课", "开放中" if self.data.is_open(self.term) else "未开放"))

    def show_users(self):
        setup(self.table_users, ["账号", "姓名", "身份", "所属单位 / 班级", "操作"],
              [128, 116, 102, 0, 150])
        for code, (name, role, unit) in self.data.users.items():
            if self.edit_users.text().strip().lower() not in (name + code).lower():
                continue
            if self.combo_role.currentIndex() and self.combo_role.currentText() != role:
                continue
            action = group(button("编辑", partial(self.edit_user, code)))
            if code != self.account:
                action = group(button("编辑",partial(self.edit_user,code)),button("删除",partial(self.remove,code)))
            append(self.table_users, code, name, tag(role), unit, action)
        self.feedback(f"共 {self.table_users.rowCount()} 位用户")

    def edit_user(self, code):
        fields = [("账号", None), ("姓名", None), ("身份", ROLES.values()), ("单位 / 班级", None)]
        values = [code, *self.data.users[code]] if code else ["", "", "学生", ""]
        if code:
            values[-1] = self.data.units[code] or values[-1]
        dialog = RecordDialog(self, "用户信息", fields, values, bool(code))
        dialog.inputs[2].setEnabled(not code)
        term,done = self.data.progress(self.data.ids.get(code))
        terms = QtW.QComboBox()
        terms.addItems(TERMS)
        terms.setCurrentIndex(term-1)
        dialog.layout().addRow("学生当前学期",terms)
        completed,search,items = self.checklist(dialog,"学生已修",done)
        def display_role(role):
            for widget in (terms,search,items):
                widget.setVisible(role=="学生")
                label = dialog.layout().labelForField(widget)
                if label:
                    label.setVisible(role=="学生")
        dialog.inputs[2].currentTextChanged.connect(display_role)
        display_role(dialog.inputs[2].currentText())
        if dialog.exec_():
            key, *row = dialog.values
            name,role,unit = row
            admin = self.data.admin
            if code:
                result = admin.update_user(key,name,unit_detail=unit,department=None if role=="学生" else unit)
            else:
                result = admin.create_user(key,name,role,unit_detail=unit,department="" if role=="学生" else unit)
            if result[0] and role=="学生":
                admin.set_progress(self.data.ids.get(key,key),terms.currentIndex()+1,completed())
            self.result(result)
        dialog.deleteLater()

    def show_catalog(self):
        setup(self.table_catalog, ["课程编号", "课程名称", "类别", "学分", "建议学期", "操作"],
              [140, 0, 100, 68, 108, 90])
        for course in self.data.courses:
            if self.edit_catalog.text().strip().lower() not in (course.name + course.code).lower():
                continue
            if self.combo_category.currentIndex() and self.combo_category.currentText() != course.category:
                continue
            append(self.table_catalog, course.code, course.name, course.category, f"{course.credits:g}",
                   f"第 {course.term} 学期", group(button("编辑", partial(self.edit_course, course))))
        self.feedback(f"共 {self.table_catalog.rowCount()} 门课程")

    def edit_course(self, course):
        fields = [("编号", None), ("名称", None), ("类别", CATEGORIES),
                  ("学分", None), ("建议学期", TERMS)]
        values = ["", "", CATEGORIES[0], 2, TERMS[self.term-1]]
        if course:
            values = [course.code, course.name, course.category, course.credits,
                      TERMS[course.term-1]]
        dialog = RecordDialog(self, "课程信息", fields, values, bool(course))
        cid = course.code if course else None
        parents, _, _ = self.checklist(dialog, "直接先修", self.data.admin.relations(cid, direct=True), cid)
        if dialog.exec_():
            code, name, cat, credit, term = dialog.values
            save = self.data.admin.update_course if course else self.data.admin.create_course
            self.result(save(code, name, cat, credit, TERMS.index(term)+1, parents()))
        dialog.deleteLater()

    def show_terms(self):
        start, end = self.data.windows[self.term]
        self.date_start.setDateTime(start)
        self.date_end.setDateTime(end)
        self.btn_switch.setText("关闭选课" if self.data.open_term == self.term else "开放选课")
        setup(self.table_terms, ["学期", "开始时间", "结束时间", "状态"], [145, 0, 0, 125], 48)
        for term, (a, b) in self.data.windows.items():
            state = "已关闭"
            if self.data.open_term == term:
                state = "开放中" if self.data.is_open(term) else ("未开始" if datetime.now() < a else "已结束")
            append(self.table_terms, TERMS[term-1], f"{a:%Y-%m-%d %H:%M}", f"{b:%Y-%m-%d %H:%M}", tag(state))
        self.feedback("使用右上角切换学期。同一时间仅开放一个学期。")

    def save_dates(self):
        start, end = [field.dateTime().toPyDateTime() for field in (self.date_start, self.date_end)]
        if start >= end:
            self.feedback("结束时间必须晚于开始时间。", True)
            return False
        result = self.data.admin.set_semester_window(self.term, start, end)
        self.result(result)
        return result[0]

    def toggle(self):
        if self.data.open_term == self.term:
            self.result(self.data.admin.close_semester(self.term))
        elif self.save_dates():
            self.result(self.data.admin.open_semester(self.term))

    def show_upload(self):
        self.feedback("仅显示首张工作表的前 20 行、前 12 列。")

    def browse(self):
        filename, _ = QtW.QFileDialog.getOpenFileName(self, "选择工作簿", "", "Excel (*.xlsx)")
        if filename:
            self.preview_file(Path(filename))

    def preview_file(self, path: Path):
        self.file = None
        self.edit_file.clear()
        self.table_upload.clear()
        self.table_upload.setRowCount(0)
        try:
            from openpyxl import load_workbook
            book = load_workbook(path, read_only=True, data_only=True)
            try:
                sheet = book.worksheets[0]
                rows = list(sheet.iter_rows(max_row=min(20, sheet.max_row or 20),
                                            max_col=min(12, sheet.max_column or 12), values_only=True))
            finally:
                book.close()
        except Exception as exc:
            self.feedback(f"无法读取工作簿，请检查文件格式。({type(exc).__name__})", True)
            return
        if not rows or not any(v is not None for row in rows for v in row):
            self.feedback("工作表为空。", True)
            return
        self.file = path
        self.edit_file.setText(path.name)
        setup(self.table_upload, [str(v or "") for v in rows[0]], [155]*len(rows[0]), 42)
        for row in rows[1:]:
            append(self.table_upload, *["" if v is None else v for v in row])
        self.show_upload()
