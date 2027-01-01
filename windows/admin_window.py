"""管理员页面。维护用户、课程和选课窗口。"""
from datetime import datetime
from contextlib import closing
from io import BytesIO
from itertools import islice
import sqlite3
from functools import partial
from pathlib import Path

from PyQt5 import QtWidgets as QtW
from PyQt5.QtCore import Qt

from config import MIN_PASSWORD_LENGTH
from database.import_data import HEADERS, SHEETS, read_workbook, import_workbook
from ui.generated.ui_admin import Ui_AdminWindow
from .common import RoleWindow, append, button, fit_screen, group, icon, setup, tag
from .constants import CATEGORIES, ROLES, TERMS


class RecordDialog(QtW.QDialog):
    """共用基本资料表单，编号已存在时只读。"""

    def __init__(self, parent, title, fields, values, editing, required_count=4):
        super().__init__(parent)
        self.required_count = required_count
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        form = QtW.QFormLayout(self)
        form.setContentsMargins(14, 12, 14, 12)
        form.setSpacing(6)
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
        if "" in self.values[:self.required_count]:
            self.error.setText("请填写完整资料。")
            return
        self.accept()


class NewUserDialog(RecordDialog):
    """新增学生时由管理员指定初始密码，教师沿用统一初始密码。"""

    def __init__(self, parent, fields, values):
        super().__init__(parent, "新增用户", fields, values, False)
        self.password = QtW.QLineEdit()
        self.confirm_password = QtW.QLineEdit()
        self.password.setPlaceholderText(f"至少 {MIN_PASSWORD_LENGTH} 位")
        form = self.layout()
        for label, field in (("初始密码", self.password), ("确认密码", self.confirm_password)):
            field.setEchoMode(QtW.QLineEdit.Password)
            form.insertRow(form.rowCount() - 2, label, field)
        self.inputs[2].currentTextChanged.connect(self.show_password_fields)
        self.show_password_fields(self.inputs[2].currentText())

    def show_password_fields(self, role):
        self.error.clear()
        for field in (self.password, self.confirm_password):
            field.clear()
            field.setVisible(role == "学生")
            self.layout().labelForField(field).setVisible(role == "学生")

    def save(self):
        if self.inputs[2].currentText() == "学生":
            password = self.password.text()
            if len(password.strip()) < MIN_PASSWORD_LENGTH:
                self.error.setText(f"初始密码去除首尾空格后至少需要 {MIN_PASSWORD_LENGTH} 位。")
                return
            if password != self.confirm_password.text():
                self.error.setText("两次输入的密码不一致。")
                return
        super().save()


class SettlementDialog(QtW.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.data = parent.data
        self.term = parent.term
        self.service = self.data.semesters
        self.setWindowTitle(TERMS[self.term-1] + " · 结算与加课")
        fit_screen(self, 760, 495)
        layout = QtW.QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.addWidget(QtW.QLabel("结算结果按学生分别保存。选中待处理学生，加课后点击“重新结算”。"))
        self.table = QtW.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["学生", "正式学分", "状态", "说明"])
        self.table.setColumnWidth(0, 185)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QtW.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtW.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtW.QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        layout.addWidget(self.table)
        self.selected = QtW.QLabel()
        self.selected.setWordWrap(True)
        self.selected.setMaximumHeight(58)
        layout.addWidget(self.selected)
        self.search = QtW.QLineEdit()
        self.search.setPlaceholderText("按课程、编号或教师筛选本学期教学班")
        self.choices = QtW.QComboBox()
        self.choices.setSizeAdjustPolicy(QtW.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        layout.addWidget(self.search)
        layout.addWidget(self.choices)
        self.notice = QtW.QLabel()
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        actions = QtW.QHBoxLayout()
        self.add_btn = button("加入正式课表", self.add)
        self.retry_btn = button("重新结算", self.retry, "primary")
        actions.addWidget(self.add_btn)
        actions.addWidget(self.retry_btn)
        actions.addStretch()
        actions.addWidget(button("关闭", self.accept))
        layout.addLayout(actions)
        self.table.itemSelectionChanged.connect(self.choose)
        self.search.textChanged.connect(self.filter)
        self.refresh()

    def refresh(self, keep=None):
        self.rows = self.service.roster(self.term)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        current = 0
        for i, row in enumerate(self.rows):
            sid = row["student_id"]
            state = {None:"未结算", 0:"待处理", 1:"已结算"}[row["settled"]]
            if sid == keep:
                current = i
            self.table.insertRow(i)
            for j, text in enumerate((row["name"]+" · "+sid, f"{row['credits']:g}", state, row["reason"] or "")):
                item = QtW.QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(i, j, item)
        if self.rows:
            self.table.selectRow(current)
        self.table.blockSignals(False)
        self.choose()

    def choose(self):
        i = self.table.currentRow()
        self.student = None
        self.taken = set()
        self.selected.setText("本期没有演示学生。" if not self.rows else "")
        if i >= 0:
            row = self.rows[i]
            sid = row["student_id"]
            classes = self.data.selector.get_enrollments(sid, self.term, "formal")
            self.taken = {c.course_id for c in classes}
            self.selected.setText("已选课程  " + ("、".join(c.course.name for c in classes) or "无"))
            self.selected.setToolTip(self.selected.text())
            if row["settled"] == 0 and row["current_term"] == self.term:
                self.student = sid
        self.retry_btn.setEnabled(bool(self.student))
        self.filter()

    def filter(self):
        self.choices.clear()
        key = self.search.text().strip().casefold()
        if self.student:
            for c in self.data.classes:
                if c.term != self.term or c.course_id in self.taken:
                    continue
                label = (f"{c.course.name} · {c.course_id} · {c.number} 班 · {c.teacher} · "
                         f"{c.course.credits:g} 学分 · {c.enrolled}/{c.capacity}")
                if key in label.casefold():
                    self.choices.addItem(label, c.class_id)
        self.add_btn.setEnabled(self.choices.count() > 0)

    def add(self):
        sid = self.student
        if not sid or not self.choices.currentData():
            return
        try:
            name = self.service.add_class(sid, self.term, self.choices.currentData())
            self.data.reload()
            self.refresh(sid)
            self.notice.setText(f"已给 {sid} 添加《{name}》，请重新结算。")
        except (ValueError, PermissionError) as exc:
            self.notice.setText(str(exc))

    def retry(self):
        sid = self.student
        if not sid:
            return
        try:
            result = self.service.settle(sid, self.term)
            self.refresh(sid)
            self.notice.setText(f"{sid} 结算成功" if result["settled"] else result["reason"])
        except (ValueError, PermissionError) as exc:
            self.notice.setText(str(exc))


class AdminWindow(RoleWindow, Ui_AdminWindow):
    def __init__(self, data):
        super().__init__(data, "admin", ["users", "catalog", "terms", "upload", "profile"])
        self.combo_role.addItems(["全部身份", *ROLES.values()])
        self.combo_category.addItems(["全部类别", *CATEGORIES])
        self.combo_source.currentIndexChanged.connect(self.show_sheet)
        self.combo_source.setEnabled(False)
        self.combo_source.setToolTip("请先点击“选择文件”载入 Excel 工作簿，再切换预览工作表")
        self.label_notice.setText("选择八学期教学班工作簿，切换工作表预览前 20 行。账号查阅表无需导入。")
        self.file = self.tables = None
        self.preview_message = "支持完整班表或旧版单表公共课程清单。"
        self.preview_failed = False
        self.confirm_import = button("确认导入", self.do_import, "primary")
        self.confirm_import.setEnabled(False)
        self.strict_benchmark = QtW.QCheckBox("严格校验基准数量")
        self.strict_benchmark.setChecked(True)
        self.strict_benchmark.setToolTip("关闭后，教学班/时段总数与 2196/2208 不同时仅提醒不阻断导入")
        self.layout_upload.addWidget(self.strict_benchmark)
        self.layout_upload.addWidget(self.confirm_import)
        self.advance_btn = button("进入下个学期", self.advance, "primary")
        self.review_btn = button("结算与加课", self.review)
        self.rules_btn = button("学分规则", self.edit_rules)
        self.reset_btn = button("重置演示", self.reset_demo, "danger")
        self.layout_termsPage.addWidget(group(self.review_btn, self.rules_btn, self.advance_btn, self.reset_btn))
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
        self.layout_dates.setSpacing(10)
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

    def advance(self):
        label = self.advance_btn.text()
        if QtW.QMessageBox.question(self, label,
                f"关闭第 {self.term} 学期选课并逐人结算正式课表？未达标学生留待处理。",
                QtW.QMessageBox.Yes | QtW.QMessageBox.No, QtW.QMessageBox.No) != QtW.QMessageBox.Yes:
            return
        try:
            results = self.data.semesters.advance(self.term)
            done = sum(item["settled"] for item in results)
            self.review(f"本次批量结算成功 {done} 人，待处理 {len(results)-done} 人。")
        except (PermissionError, ValueError) as exc:
            self.feedback(str(exc), True)

    def review(self, message=None):
        self.data.reload()
        try:
            dialog = SettlementDialog(self)
            if message:
                dialog.notice.setText(message)
            dialog.exec_()
            dialog.deleteLater()
            self.data.reload()
            self.refresh()
        except PermissionError as exc:
            self.feedback(str(exc), True)

    def reset_demo(self):
        if QtW.QMessageBox.warning(self, "重置演示",
                "将关闭选课，并清除本届全部新建学生的选退课、确认、已修及结算记录，"
                "回到第一学期。保留账号、排课和旧库学生数据。此操作不可撤销。",
                QtW.QMessageBox.Yes | QtW.QMessageBox.No, QtW.QMessageBox.No) == QtW.QMessageBox.Yes:
            try:
                self.data.semesters.reset()
                self.combo_semester.setCurrentIndex(0)
                self.result((True, "演示已重置，选课窗口已关闭。"))
            except PermissionError as exc:
                self.feedback(str(exc), True)

    def report_import(self, title, message, errors):
        self.feedback(message, bool(errors))
        box = QtW.QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.PlainText)
        box.setText(message)
        if errors:
            box.setDetailedText("\n".join(errors))
        box.exec_()

    def do_import(self):
        if not self.file:
            self.feedback("请先预览有效的工作簿。", True)
            return
        try:
            if self.file.read_bytes() != self.content:
                self.feedback("文件已修改，请重新选择预览。", True)
                return
            if self.tables is not None:
                report = import_workbook(
                    self.data.path,
                    self.data.semesters.actor,
                    self.tables,
                    preview=False,
                    strict_benchmark=self.strict_benchmark.isChecked(),
                )
                self.data.reload()
                self.report_import("完整班表导入", self.summary_text(report), report["errors"])
            else:
                report = self.data.admin.import_electives(self.file)
                self.data.reload()
                msg = "新增 {inserted}，更新 {updated}，失败 {failed}".format(**report)
                self.report_import("公共课程导入", msg, report["errors"])
        except (ValueError, PermissionError, OSError, sqlite3.Error) as exc:
            self.feedback(f"导入失败：{exc}", True)

    @staticmethod
    def summary_text(report):
        rows = ["存在冲突，未写入任何记录。" if report["errors"] else "校验通过"]
        for key in SHEETS:
            rows.append(f"{key}  新增 {report['added'][key]}  跳过 {report['skipped'][key]}  冲突 {report['conflicts'][key]}")
        return "\n".join(rows)

    def checklist(self, dialog, label, checked, exclude=None, exclude_codes=None, show_term=False, prefer_before_term=None):
        search = QtW.QLineEdit()
        search.setPlaceholderText("按课程编号或名称搜索")
        items = QtW.QListWidget()
        items.setMinimumHeight(140)
        items.setSizePolicy(QtW.QSizePolicy.Expanding, QtW.QSizePolicy.Expanding)
        items.setSelectionMode(QtW.QAbstractItemView.NoSelection)
        fit_screen(dialog, 500, 520)

        excluded = set(exclude_codes or ())
        if exclude:
            excluded.add(exclude)

        candidates = [c for c in self.data.courses if c.code not in excluded]
        if prefer_before_term is not None:
            candidates.sort(key=lambda c: (0 if c.term < prefer_before_term else 1, c.term, c.code))

        for c in candidates:
            text = f"{c.code}  {c.name}（第{c.term}学期）" if show_term else f"{c.code}  {c.name}"
            item = QtW.QListWidgetItem(text, items)
            item.setData(Qt.UserRole, c.code)
            item.setCheckState(Qt.Checked if c.code in checked else Qt.Unchecked)

        toggled_by_qt = set()

        def mark_qt_toggle(item):
            toggled_by_qt.add(item.data(Qt.UserRole))

        def toggle_item(item):
            code = item.data(Qt.UserRole)
            if code in toggled_by_qt:
                toggled_by_qt.discard(code)
                return
            new_state = Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked
            item.setCheckState(new_state)
            toggled_by_qt.discard(code)

        items.itemChanged.connect(mark_qt_toggle)
        items.itemClicked.connect(toggle_item)

        def filter_items(text):
            for i in range(items.count()):
                item = items.item(i)
                item.setHidden(text.casefold() not in item.text().casefold())

        search.textChanged.connect(filter_items)
        # 直接插入到错误提示和操作按钮之前，避免 QFormLayout.takeRow() 导致按钮不可见
        form = dialog.layout()
        insert_at = max(0, form.rowCount() - 2)
        form.insertRow(insert_at, label, search)
        form.insertRow(insert_at + 1, items)

        def chosen():
            return [items.item(i).data(Qt.UserRole) for i in range(items.count())
                    if items.item(i).checkState() == Qt.Checked]

        return chosen, search, items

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
        fields = [("账号", None), ("姓名", None), ("身份", ROLES.values() if code else ["学生", "教师"]), ("单位 / 班级", None)]
        values = [code, *self.data.users[code]] if code else ["", "", "学生", ""]
        if code:
            values[-1] = self.data.units[code] or values[-1]
        dialog = RecordDialog(self, "用户信息", fields, values, True) if code else NewUserDialog(self, fields, values)
        dialog.inputs[2].setEnabled(not code)
        if code:
            dialog.inputs[0].setToolTip("账号创建后不可修改")
            dialog.inputs[2].setToolTip("已有用户不支持修改身份")
        term, done = self.data.progress(self.data.ids.get(code))
        terms = QtW.QComboBox()
        terms.addItems(TERMS)
        terms.setCurrentIndex(term - 1)
        form = dialog.layout()
        form.insertRow(max(0, form.rowCount() - 2), "学生当前学期", terms)
        completed, search, items = self.checklist(dialog, "学生已修", done, show_term=True)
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
                password = dialog.password.text() if role == "学生" else None
                result = admin.create_user(key, name, role, password=password, unit_detail=unit,
                                           department="" if role == "学生" else unit)
            if result[0] and role=="学生":
                admin.set_progress(self.data.ids.get(key,key),terms.currentIndex()+1,completed())
            self.result(result)
        dialog.deleteLater()

    def edit_rules(self):
        rules = self.data.admin.get_rules()
        fields = [
            ("每学期最低学分（1–6学期）", None),
            ("每学期最高学分", None),
            ("毕业最低总学分", None),
        ]
        values = [
            rules.get("min_credits_per_semester", "15"),
            rules.get("max_credits_per_semester", "35"),
            rules.get("graduation_min_credits", "143"),
        ]
        dialog = RecordDialog(self, "系统学分规则设置", fields, values, False, required_count=3)
        dialog.inputs[0].setEnabled(True)
        if dialog.exec_():
            min_c, max_c, grad_c = dialog.values
            values = {
                "min_credits_per_semester": min_c,
                "max_credits_per_semester": max_c,
                "graduation_min_credits": grad_c,
            }
            ok, msg = self.data.admin.set_rules(values)
            if not ok:
                self.feedback(msg, True)
                dialog.deleteLater()
                return
            self.data.reload()
            self.refresh()
            self.feedback("系统学分规则已保存并生效。")
        dialog.deleteLater()

    def remove_course(self, course):
        reply = QtW.QMessageBox.question(
            self,
            "删除课程",
            f"确认删除课程《{course.name}》（{course.code}）？（有关联教学班或记录时无法删除）",
            QtW.QMessageBox.Yes | QtW.QMessageBox.No,
            QtW.QMessageBox.No,
        )
        if reply == QtW.QMessageBox.Yes:
            self.result(self.data.admin.delete_course(course.code))

    def show_catalog(self):
        setup(self.table_catalog, ["课程编号", "课程名称", "类别", "学分", "建议学期", "操作"],
              [140, 0, 100, 68, 108, 140])
        for course in self.data.courses:
            if self.edit_catalog.text().strip().lower() not in (course.name + course.code).lower():
                continue
            if self.combo_category.currentIndex() and self.combo_category.currentText() != course.category:
                continue
            actions = group(
                button("编辑", partial(self.edit_course, course)),
                button("删除", partial(self.remove_course, course), "danger"),
            )
            append(self.table_catalog, course.code, course.name, course.category, f"{course.credits:g}",
                   f"第 {course.term} 学期", actions)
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
        blocked = set(self.data.admin.relations(cid, reverse=True)) if cid else set()
        current_term = course.term if course else self.term
        parents, _, _ = self.checklist(
            dialog,
            "直接先修",
            self.data.admin.relations(cid, direct=True),
            exclude=cid,
            exclude_codes=blocked,
            show_term=True,
            prefer_before_term=current_term,
        )
        if dialog.exec_():
            code, name, cat, credit, term = dialog.values
            save = self.data.admin.update_course if course else self.data.admin.create_course
            self.result(save(code, name, cat, credit, TERMS.index(term)+1, parents()))
        dialog.deleteLater()

    def show_terms(self):
        self.advance_btn.setText("结束第八学期" if self.term==8 else "进入下个学期")
        start, end = self.data.windows[self.term]
        self.date_start.setDateTime(start)
        self.date_end.setDateTime(end)
        self.btn_switch.setText("关闭选课" if self.data.open_term == self.term else "开放选课")
        setup(self.table_terms, ["学期", "开始时间", "结束时间", "状态"], [145, 0, 0, 125], 48)
        status_colors = {
            "开放中": ("#087963", "#def6ed"),
            "未开始": ("#ac5512", "#fff1df"),
            "已结束": ("#b42336", "#fdecef"),
            "已关闭": ("#64748b", "#f1f5f9"),
        }
        for term, (a, b) in self.data.windows.items():
            state = "已关闭"
            if self.data.open_term == term:
                state = "开放中" if self.data.is_open(term) else ("未开始" if datetime.now() < a else "已结束")
            fg, bg = status_colors[state]
            append(self.table_terms, TERMS[term-1], f"{a:%Y-%m-%d %H:%M}", f"{b:%Y-%m-%d %H:%M}", tag(state, fg, bg))
        self.feedback("使用右上角切换学期。同一时间仅开放一个学期。")

    def save_dates(self):
        start, end = [field.dateTime().toPyDateTime() for field in (self.date_start, self.date_end)]
        if start >= end:
            self.feedback("结束时间必须晚于开始时间。", True)
            return False
        result = self.data.admin.set_semester_window(self.term, start, end)
        ok, msg = result
        if ok:
            msg = f"已保存第 {self.term} 学期选课时间：{start:%Y-%m-%d %H:%M} 至 {end:%Y-%m-%d %H:%M}"
        self.result((ok, msg))
        return ok

    def toggle(self):
        if self.data.open_term == self.term:
            self.result(self.data.admin.close_semester(self.term))
        elif self.save_dates():
            self.result(self.data.admin.open_semester(self.term))

    def show_upload(self):
        self.feedback(self.preview_message, self.preview_failed)

    def browse(self):
        filename, _ = QtW.QFileDialog.getOpenFileName(self, "选择工作簿", "", "Excel (*.xlsx)")
        if filename:
            self.preview_file(Path(filename))

    def show_sheet(self):
        if not self.tables:
            return
        name = self.combo_source.currentText()
        if name in self.tables:
            self.render_rows(SHEETS[name], [row for _, row in self.tables[name][:20]])

    def render_rows(self, headers, rows):
        setup(self.table_upload, headers, [155]*len(headers), 42)
        for row in rows:
            append(self.table_upload, *["" if v is None else v for v in row])

    def preview_file(self, path: Path):
        from openpyxl import load_workbook
        self.file = self.tables = None
        self.confirm_import.setEnabled(False)
        self.confirm_import.setToolTip("")
        self.combo_source.clear()
        self.combo_source.setEnabled(False)
        self.edit_file.clear()
        self.table_upload.clear()
        self.table_upload.setRowCount(0)
        self.preview_failed = True
        try:
            self.content = path.read_bytes()
            with closing(load_workbook(BytesIO(self.content), read_only=True, data_only=True)) as book:
                complete = len(book.sheetnames) > 1 or book.sheetnames[0] in SHEETS
                if not complete:
                    rows = list(islice(book.worksheets[0].values, 21))
                    if not rows or any("密码" in str(h) for h in rows[0]):
                        raise ValueError("请勿上传账号查阅表或空表。")
                    self.combo_source.addItem("公共课程清单")
                    self.combo_source.setEnabled(True)
                    self.render_rows([str(k or "") for k in rows[0]], rows[1:])
                    if not set(HEADERS[:7]).issubset({str(k).strip() for k in rows[0]}):
                        raise ValueError("未找到公共课程清单的必要表头。")
                    self.preview_message = "旧版清单仅导入公共课程，不创建教学班。"
            if complete:
                self.tables = read_workbook(self.content)
                for key in SHEETS:
                    self.combo_source.addItem(key)
                self.combo_source.setEnabled(True)
                self.show_sheet()
                report = import_workbook(
                    self.data.path,
                    self.data.semesters.actor,
                    self.tables,
                    strict_benchmark=self.strict_benchmark.isChecked(),
                )
                msg = self.summary_text(report)
                if report["errors"]:
                    self.preview_message = f"发现 {len(report['errors'])} 个问题，请修正后重新预览。"
                    self.report_import("班表预检", msg, report["errors"])
                    return
                self.preview_message = "预检通过 · " + "   ".join(f"{k} {len(v)}" for k,v in self.tables.items())
                self.confirm_import.setToolTip(msg)
            self.preview_failed = False
            self.file = path
            self.edit_file.setText(path.name)
            self.confirm_import.setEnabled(True)
        except Exception as exc:
            self.preview_message = f"无法读取工作簿：{exc}"
        self.show_upload()
