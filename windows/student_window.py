"""学生端课程浏览、选退课、课表及学分展示。"""
from functools import partial

from PyQt5 import QtWidgets as QtW
from PyQt5.QtCore import Qt, QSize, QTimer, QSignalBlocker, QEvent

from ui.generated.ui_student import Ui_StudentWindow
from .common import (
    RoleWindow, append, button, describe, export_schedule_xlsx,
    fit_screen, group, icon, setup, tag, time_text,
)
from .constants import CATEGORIES, DAYS, TERMS
from services.credit_service import calculate_credits
from models.course import CATEGORY_MIN_CREDITS
from config import GRADUATION_MIN_CREDITS

# 课程分类图标配色：绀青蓝深浅 + 谷黄点缀，跟随校色。
COLORS = [
    ("code", "#00489b", "#e8f0fa"), ("globe", "#1f5fa8", "#dbe9f8"),
    ("math", "#3a72b8", "#e3eefb"), ("mountain", "#c9971a", "#fff4d6"),
    ("map", "#2f6fbf", "#dbe9f8"), ("layers", "#00489b", "#e8f0fa"),
]


class DetailListDialog(QtW.QDialog):
    """使用固定大小、可滚动的列表展示较长的课程明细。"""

    def __init__(self, parent, title, lines):
        super().__init__(parent)
        self.setWindowTitle(title)
        layout = QtW.QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        heading = QtW.QLabel(title)
        heading.setObjectName("label_picked")
        layout.addWidget(heading)
        self.items = QtW.QListWidget()
        self.items.setSelectionMode(QtW.QAbstractItemView.NoSelection)
        self.items.setWordWrap(True)
        self.items.setStyleSheet(
            "QListWidget { background:white; border:1px solid #d9e7f7; border-radius:10px; padding:6px; }"
            "QListWidget::item { padding:6px 8px; border-bottom:1px solid #e8f0fa; }"
        )
        self.items.addItems(list(lines))
        layout.addWidget(self.items, 1)
        actions = QtW.QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("关闭", self.accept, "primary"))
        layout.addLayout(actions)
        fit_screen(self, 760, 520)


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
        self.table_selected.cellClicked.connect(self.details)
        self.table_courses.itemClicked.connect(self.course_details)
        self.credit_filter = QtW.QComboBox()
        self.credit_filter.addItems(["全部学分"]+[f"{v:g}" for v in sorted({c.credits for c in data.courses})])
        self.layout_filters.insertWidget(3,self.credit_filter)
        self.credit_filter.currentIndexChanged.connect(self.show_courses)
        self.confirm_button = button("核对学分",self.confirm_credits)
        self.layout_picked.addWidget(self.confirm_button)
        self.pending_button = button("待修",self.show_pending)
        self.collapsed = set()
        self.control_rows = []
        self.course_icons = [icon(name, color) for name, color, _ in COLORS]
        tree = self.table_courses
        tree.setIndentation(16)
        header = tree.header()
        header.setMinimumSectionSize(44)
        for i, width in enumerate(self.tree_column_widths()):
            if width:
                tree.setColumnWidth(i, width)
            header.setSectionResizeMode(i, header.Stretch if not width else header.Interactive)
        # 等 Qt 完成滚动、展开和布局后，只补齐当前视口需要的控件。
        self.controls_timer = QTimer(self)
        self.controls_timer.setSingleShot(True)
        self.controls_timer.timeout.connect(self.fill_visible_controls)
        tree.viewport().installEventFilter(self)
        for signal in (tree.verticalScrollBar().valueChanged, tree.verticalScrollBar().rangeChanged,
                       tree.expanded, tree.collapsed):
            signal.connect(lambda *_: self.controls_timer.start(0))
        actions = QtW.QHBoxLayout()
        self.btn_refresh = button("刷新", self.refresh)
        actions.addWidget(self.pending_button)
        actions.addWidget(self.btn_refresh)
        actions.addStretch()
        actions.addWidget(button("全部展开", self.table_courses.expandAll))
        actions.addWidget(button("全部折叠", self.table_courses.collapseAll))
        self.layout_coursesPage.insertLayout(1, actions)
        self.full_audit = QtW.QCheckBox("毕业审核（全部已通过课程）")
        self.full_audit.toggled.connect(self.show_credits)
        credits_top = QtW.QHBoxLayout()
        credits_top.addWidget(self.full_audit)
        credits_top.addStretch()
        self.btn_missing_courses = button("查看缺修必修", self.show_missing_courses)
        self.btn_passed_courses = button("已修课程明细", self.show_passed_courses)
        credits_top.addWidget(self.btn_missing_courses)
        credits_top.addWidget(self.btn_passed_courses)
        self.layout_creditsPage.insertLayout(0, credits_top)

        self.btn_export_schedule = button("导出课表 Excel", self.export_schedule)
        self.page_schedule.layout().addWidget(self.btn_export_schedule, 0, Qt.AlignRight)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_if_active)
        self.refresh_timer.start(20000)
        self.go("courses")

    def refresh_if_active(self):
        if (self.isVisible() and self.stack.currentWidget() is self.page_courses
                and self.mode == "正式选课" and not QtW.QApplication.activeModalWidget()
                and self.data.entered == (self.mode, self.term, True)):
            self.refresh()

    def confirm_credits(self):
        if self.mode=="正式选课":
            ok,msg = self.data.selector.confirm_semester(self.data.student,self.term)
            self.refresh()
            self.feedback(msg,not ok)
            return
        ok,msg = self.data.selector.check_minimum(self.data.student,self.term,self.mode)
        self.feedback(("学分符合要求。" if ok else "未达最低要求。")+msg,not ok)

    def show_pending(self):
        QtW.QMessageBox.information(self,"本学期待修",chr(10).join(self.data.pending.values()) or "无待修课程")

    def column_widths(self):
        if self.width() < 1070:
            return [0, 68, 52, 93, 90, 92, 70]
        return [0, 84, 59, 120, 97, 101, 90]

    def tree_column_widths(self):
        if self.width() < 1070:
            return [0, 112, 72, 44, 112, 74, 74]
        return [0, 150, 88, 52, 126, 88, 86]

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.edit_query.setPlaceholderText("课程名、编号或教师" if self.width() < 1010 else "搜索课程名、编号或教师")
        for i, width in enumerate(self.column_widths()):
            if width:
                self.table_selected.setColumnWidth(i, width)
        for i, width in enumerate(self.tree_column_widths()):
            if width:
                self.table_courses.setColumnWidth(i, width)

    @property
    def mode(self):
        return self.combo_mode.currentText()

    def summary(self):
        self.picked = self.data.selection(self.mode, self.term, refresh=self.stack.currentWidget() is self.page_courses)
        options = ["全部学分"] + [f"{v:g}" for v in sorted({c.credits for c in self.data.courses})]
        combo = self.credit_filter
        if options != [combo.itemText(i) for i in range(combo.count())]:
            previous = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(options)
            combo.setCurrentText(previous)
            combo.blockSignals(False)
        formal = self.mode == "正式选课"
        settled = self.data.selector.is_settled(self.data.student, self.term)
        current_term = self.data.progress(self.data.student)[0]
        same_term = self.term == current_term
        opened = self.data.is_open(self.term)
        confirmed = formal and self.data.selector.confirmed(self.data.student, self.term)
        if formal and settled:
            self.confirm_button.setText("已结算")
            self.confirm_button.setEnabled(False)
        elif formal:
            if not same_term:
                self.confirm_button.setText("非当前学期")
                self.confirm_button.setEnabled(False)
            elif not opened:
                self.confirm_button.setText("未开放")
                self.confirm_button.setEnabled(False)
            else:
                self.confirm_button.setText("已确认" if confirmed else "确认正式课表")
                self.confirm_button.setEnabled(not confirmed)
        else:
            self.confirm_button.setText("核对学分")
            self.confirm_button.setEnabled(True)
        self.pending_button.setText(f"待修 {len(self.data.pending)}")
        credits = calculate_credits(self.picked)
        if settled:
            formal_status = "已结算"
        elif not same_term:
            formal_status = "非当前学期"
        else:
            formal_status = "开放中" if opened else "未开放"
        self.stats(("本学期已选", f"{len(self.picked)} 门"), ("已选学分", f"{credits:g}"),
                   ("正式选课", formal_status))

    def reset(self):
        with QSignalBlocker(self.edit_query):
            self.edit_query.clear()
        for combo in (self.credit_filter, self.combo_category, self.combo_day, self.combo_status):
            with QSignalBlocker(combo):
                combo.setCurrentIndex(0)
        self.show_courses()

    def matches(self, section):
        course = section.course
        if self.credit_filter.currentIndex() and course.credits != float(self.credit_filter.currentText()):
            return False
        query = self.edit_query.text().strip().casefold()
        if query not in (course.name + course.code + section.teacher).casefold():
            return False
        if self.combo_category.currentIndex() and course.category != self.combo_category.currentText():
            return False
        day = self.combo_day.currentIndex() - 1
        if day >= 0 and all(s[0] != day for s in section.slots):
            return False
        state = self.data.availability(section, self.mode)
        status = {"已选": "已选", "可选": "可选", "已选其他班": "可选"}.get(state, "不可选")
        return not self.combo_status.currentIndex() or status == self.combo_status.currentText()

    def show_courses(self):
        sections = [s for s in self.data.classes
                    if s.term == self.term and self.matches(s)]
        self.list_course_tree(sections)

    def list_course_tree(self, sections):
        """自主选课：按课程分组的两级树，一级课程、二级教学班。"""
        tree = self.table_courses
        tree.setUpdatesEnabled(False)
        try:
            self.populate_course_tree(sections)
        finally:
            tree.setUpdatesEnabled(True)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize and obj is self.table_courses.viewport():
            self.controls_timer.start(0)
        return super().eventFilter(obj, event)

    def fill_visible_controls(self):
        tree = self.table_courses
        if self.stack.currentWidget() is not self.page_courses:
            return
        height = tree.viewport().height()
        item = tree.itemAt(1, 1)
        visible = []
        while item is not None and tree.visualItemRect(item).top() < height:
            if item.parent() is not None:
                visible.append(item)
            item = tree.itemBelow(item)
        # 滚动后回收离屏控件，防止浏览完整学期后又积累数百个按钮。
        for item in self.control_rows:
            if item not in visible:
                tree.removeItemWidget(item, 5)
                tree.removeItemWidget(item, 6)
        for item in visible:
            if tree.itemWidget(item, 6) is None:
                status, action = self.controls(item.data(0, Qt.UserRole))
                tree.setItemWidget(item, 5, status)
                tree.setItemWidget(item, 6, group(action))
        self.control_rows = visible

    def populate_course_tree(self, sections):
        tree = self.table_courses
        groups = {}
        for section in sections:
            groups.setdefault(section.course.code, []).append(section)
        # Qt 的批量展开/折叠不保证逐个发送节点信号。
        for i in range(tree.topLevelItemCount()):
            node = tree.topLevelItem(i)
            if node.isExpanded():
                self.collapsed.discard(node.text(1))
            else:
                self.collapsed.add(node.text(1))
        scroll = tree.verticalScrollBar()
        position = scroll.value()
        self.control_rows.clear()
        tree.clear()
        self.visible_classes = sections
        for classes in groups.values():
            course = classes[0].course
            parent = QtW.QTreeWidgetItem(tree)
            parent.setText(0, course.name)
            parent.setText(1, course.code)
            parent.setText(2, course.category)
            parent.setText(3, f"{course.credits:g}")
            parent.setText(4, f"{len(classes)} 个教学班")
            parent.setData(0, Qt.UserRole, None)
            color_idx = self.data.course_index.get(course.code, 0)
            parent.setIcon(0, self.course_icons[color_idx % len(self.course_icons)])
            font = parent.font(0)
            font.setBold(True)
            parent.setFont(0, font)
            parent.setSizeHint(0, QSize(0, 44))
            parent.setExpanded(course.code not in self.collapsed)
            for section in classes:
                child = QtW.QTreeWidgetItem(parent)
                child.setText(0, f"{section.teacher}  {section.number} 班")
                child.setText(1, time_text(section))
                child.setText(4, f"{section.enrolled} / {section.capacity}")
                child.setData(0, Qt.UserRole, section)
                child.setSizeHint(0, QSize(0, max(56, len(section.slots) * 22 + 10)))
        tree.doItemsLayout()
        scroll.setValue(position)
        self.fill_visible_controls()
        if sections:
            self.feedback(f"共 {len(groups)} 门课程 / {len(sections)} 个教学班    ·    点击教学班查看详情和先修要求")
        else:
            self.feedback("未找到匹配课程，请重置筛选条件或切换学期。")

    def controls(self, section):
        state = self.data.availability(section, self.mode)
        chosen = state == "已选"
        if state == "可选":
            status = tag(state, "#087963", "#def6ed")
        elif state == "已修完":
            status = tag(state, "#2d6a4f", "#e6f4ea")
        elif chosen:
            status = tag(state)
        else:
            status = tag(state, "#ac5512", "#fff1df")
        in_picked = any(item.class_id == section.class_id for item in getattr(self, "picked", []))
        if state == "已选其他班":
            action = button("换班", partial(self.change, section, False))
        elif state == "已修完" and self.mode == "模拟选课" and in_picked:
            action = button("退选", partial(self.change, section, True), "danger")
        elif chosen or state == "可选":
            action_text = "预选" if self.mode == "模拟选课" else "选课"
            action = button("退选" if chosen else action_text,
                            partial(self.change, section, chosen),
                            "danger" if chosen else "primary")
        else:
            action = button("原因", partial(self.info, section))
        return status, action

    def show_selected(self):
        self.list_classes(self.table_selected, self.picked)

    def list_classes(self, table, sections):
        self.visible_classes = sections
        setup(table, ["课程信息", "教师", "学分", "上课时间", "已选 / 容量", "状态", "操作"],
              self.column_widths(), 68)
        table.horizontalHeaderItem(0).setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        table.horizontalHeaderItem(0).setText("   课程信息")
        for section in sections:
            status, action = self.controls(section)
            color_idx = self.data.course_index.get(section.course.code, 0)
            append(table, course_cell(section, color_idx),
                   section.teacher, f"{section.course.credits:g}", time_text(section),
                   f"{section.enrolled} / {section.capacity}", status, group(action))
            if len(section.slots) > 2:
                table.setRowHeight(table.rowCount()-1, len(section.slots)*22+10)
        if sections:
            self.feedback(f"共 {len(sections)} 个教学班    ·    点击课程查看详情和先修要求")
        else:
            self.feedback("本学期暂无已选课程，可前往自主选课添加。")

    def details(self, row, column):
        if column != 6 and 0 <= row < len(self.visible_classes):
            self.info(self.visible_classes[row])

    def course_details(self, item, column):
        """树形节点点击：仅教学班节点弹详情，课程节点与操作列不弹。"""
        section = item.data(0, Qt.UserRole)
        if section is not None and column != 6:
            self.info(section)

    def info(self, section):
        state = self.data.availability(section, self.mode)
        reason = self.data.states[section.class_id][1]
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
            if c.category in ("通识选修","个性课程"):
                continue
            if not term or term == c.term:
                append(self.table_plan, c.name, c.category, f"{c.credits:g}", f"第 {c.term} 学期",
                       c.prerequisite or "无")
        self.feedback(f"专业培养方案  ·  共 {self.table_plan.rowCount()} 门课程")

    def export_schedule(self):
        default_name = f"课表_{self.account}_第{self.term}学期.xlsx"
        ok, message = export_schedule_xlsx(self, self.picked, default_name)
        if message:
            self.feedback(message, not ok)

    def show_missing_courses(self):
        full = self.full_audit.isChecked()
        result = self.data.selector.graduation(self.data.student, None if full else self.term)
        missing_ids = result["missing"]
        if not missing_ids:
            QtW.QMessageBox.information(self, "缺修必修课程", "全部必修课程均已通过！")
            return
        course_by_id = {c.code: c for c in self.data.courses}
        lines = []
        for cid in missing_ids:
            course = course_by_id.get(cid)
            if course:
                lines.append(f"{cid}  {course.name}（{course.category}，{course.credits:g} 学分，建议第 {course.term} 学期）")
            else:
                lines.append(cid)
        dialog = DetailListDialog(self, f"缺修必修课程（共 {len(lines)} 门）", lines)
        dialog.exec_()
        dialog.deleteLater()

    def show_passed_courses(self):
        full = self.full_audit.isChecked()
        records = self.data.get_passed_records(self.data.student, None if full else self.term)
        if not records:
            QtW.QMessageBox.information(self, "已修课程明细", "当前范围内暂无已通过课程。")
            return
        lines = []
        for row in records:
            score_text = "" if row["score"] is None else f"，成绩 {row['score']:g}"
            lines.append(
                f"第 {row['semester_id']} 学期  {row['course_id']}  {row['course_name']}"
                f"（{row['category']}，{row['credits']:g} 学分{score_text}）"
            )
        dialog = DetailListDialog(self, f"已修课程明细（共 {len(lines)} 门）", lines)
        dialog.exec_()
        dialog.deleteLater()

    def show_credits(self):
        setup(self.table_credits, ["类别", "已获得", "要求", "剩余", "进度", "完成度"],
              [126, 90, 90, 90, 0, 95], 51)
        full = self.full_audit.isChecked()
        result = self.data.selector.graduation(self.data.student, None if full else self.term)
        self.btn_missing_courses.setText(f"查看缺修必修 ({len(result['missing'])})")
        for category in CATEGORIES:
            earned = result["earned"][category]
            target = CATEGORY_MIN_CREDITS[category]
            ratio = (earned / target) if target > 0 else 1.0
            bar = QtW.QProgressBar()
            bar.setFixedHeight(10)
            bar.setTextVisible(False)
            bar.setValue(min(100, round(100 * ratio)))
            append(self.table_credits, category, earned, target, max(0, target - earned), group(bar),
                   f"{ratio:.1%}")
        total = result["total"]
        required_total = result.get("required_total", GRADUATION_MIN_CREDITS)
        scope = "全部已通过" if full else f"第 {self.term} 学期开始前"
        self.label_credits.setText(f"{scope}    {total:g} / {required_total:g} 学分")
        self.feedback("已满足毕业要求" if result["eligible"] else
                      f"尚未达到毕业要求，未通过必修课 {len(result['missing'])} 门。仅统计已通过课程。")
