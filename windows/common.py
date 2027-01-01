"""各角色共享的外观、表格和窗口导航。"""
from pathlib import Path

from PyQt5 import QtCore as QtC, QtGui as QtG, QtWidgets as QtW
from PyQt5.QtCore import Qt
from PyQt5.QtSvg import QSvgRenderer

from .constants import DAYS, TERMS

ASSETS = Path(__file__).resolve().parents[1] / "resources"
ICONS = ASSETS / "icons"
IMAGES = ASSETS / "images"


def icon(name, color="#62728A"):
    xml = (ICONS / f"{name}.svg").read_text(encoding="utf-8")
    renderer = QSvgRenderer(xml.replace("#62728A", color).encode())
    pixmap = QtG.QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    painter = QtG.QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QtG.QIcon(pixmap)


class Landscape(QtC.QObject):
    """按可用宽度绘制山景，左侧留出文字区域。"""

    def __init__(self, frame, cover):
        super().__init__(frame)
        self.svg = QSvgRenderer(str(ASSETS / "images/valley.svg"))
        self.cover = cover
        frame.installEventFilter(self)

    def eventFilter(self, frame, event):
        if event.type() != QtC.QEvent.Paint:
            return False
        painter = QtG.QPainter(frame)
        painter.setRenderHint(QtG.QPainter.Antialiasing)
        w, h = frame.width(), frame.height()
        clip = QtG.QPainterPath()
        radius = 0 if self.cover else 15
        clip.addRoundedRect(QtC.QRectF(frame.rect()), radius, radius)
        painter.setClipPath(clip)
        painter.fillRect(frame.rect(), QtG.QColor("#e8f0fa"))
        if self.cover:
            height = max(w * 230 / 600, min(320, h * 0.46))
            width = height * 600 / 230
            self.svg.render(painter, QtC.QRectF(w-width, h-height, width, height))
            fade = QtG.QLinearGradient(0, h-height, 0, h-height*0.57)
            fade.setColorAt(0, QtG.QColor("#e8f0fa"))
            fade.setColorAt(1, QtG.QColor("#00e8f0fa"))
            painter.fillRect(frame.rect(), fade)
        else:
            width = min(w * 0.5, 382)
            height = width * 230 / 600
            self.svg.render(painter, QtC.QRectF(w-width, (h-height)/2, width, height))
        painter.end()
        return True


def style(window, cover=False):
    # 校徽：使用真实的武汉理工大学校徽资源，不伪造正式校徽。
    emblem = QtG.QPixmap(str(IMAGES / "wut_emblem.png"))
    window.setWindowIcon(QtG.QIcon(emblem))
    window.label_logo.setPixmap(emblem.scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    window.setWindowTitle("武汉理工大学学生选课管理系统")
    window.label_brand.setText("武汉理工大学")
    if cover:
        window.label_headline.setText("学生选课管理系统")
        window.label_tagline.setText("—— CourseHUB")
    sheet = (ASSETS / "styles/coursehub.qss").read_text(encoding="utf-8")
    window.setStyleSheet(sheet.replace("@icons", ICONS.as_posix()))
    window.landscape = Landscape(window.frame_cover if cover else window.frame_summary, cover)
    for btn in window.findChildren(QtW.QPushButton):
        btn.setCursor(Qt.PointingHandCursor)


def fit_screen(window, width, height):
    """按 Qt 的逻辑像素计算可用区域，给标题栏和边框留出空间。"""
    screen = QtW.QApplication.screenAt(QtG.QCursor.pos()) or QtW.QApplication.primaryScreen()
    area = screen.availableGeometry()
    window.resize(min(width, area.width() - 24), min(height, area.height() - 56))
    window.move(area.center() - window.rect().center())


def button(text, callback, kind="link"):
    btn = QtW.QPushButton(text)
    btn.setProperty("kind", kind)
    btn.setCursor(Qt.PointingHandCursor)
    btn.clicked.connect(lambda: callback())
    return btn


def group(*widgets):
    box = QtW.QWidget()
    row = QtW.QHBoxLayout(box)
    row.setContentsMargins(4, 0, 4, 0)
    row.setAlignment(Qt.AlignCenter)
    for widget in widgets:
        row.addWidget(widget)
    return box


def setup(table, titles, widths, height=56):
    """宽度为 0 的列自动填充剩余空间。"""
    table.clear()
    table.setRowCount(0)
    table.setColumnCount(len(titles))
    table.setHorizontalHeaderLabels(titles)
    table.setShowGrid(False)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(height)
    table.setEditTriggers(QtW.QAbstractItemView.NoEditTriggers)
    table.setSelectionMode(QtW.QAbstractItemView.NoSelection)
    table.setVerticalScrollMode(QtW.QAbstractItemView.ScrollPerPixel)
    head = table.horizontalHeader()
    head.setMinimumSectionSize(46)
    for i, width in enumerate(widths):
        head.setSectionResizeMode(i, head.Fixed if width else head.Stretch)
        if width:
            table.setColumnWidth(i, width)


def append(table, *values):
    row = table.rowCount()
    table.insertRow(row)
    for col, value in enumerate(values):
        if isinstance(value, QtW.QWidget):
            table.setCellWidget(row, col, value)
        else:
            item = QtW.QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            item.setTextAlignment(Qt.AlignCenter)
            table.setItem(row, col, item)


def tag(text, color="#00489b", bg="#e8f0fa"):
    label = QtW.QLabel(text)
    label.setStyleSheet(f"color:{color};background:{bg};font-size:12px;"
                        "border-radius:6px;padding:4px 8px;font-weight:bold;")
    return group(label)


def time_text(section):
    return "\n".join(f"{DAYS[day]} {start}–{end} 节" for day, start, end, _ in section.slots)


def describe(section):
    course = section.course
    slots = "\n".join(f"{DAYS[d]} {a}–{b} 节    {room}" for d, a, b, room in section.slots)
    lines = [
        f"{course.name}  ·  {section.number} 班",
        f"{course.code}   {course.category}   {course.credits:g} 学分",
        "",
        f"教师    {section.teacher}",
    ]
    if course.department:
        lines.append(f"学院    {course.department}")
    lines.append(slots)
    lines.append(f"已选    {section.enrolled} / {section.capacity} 人")
    lines.append(f"先修    {course.prerequisite or '无'}")
    hour_parts = []
    if course.total_hours > 0:
        hour_parts.append(f"总 {course.total_hours:g}")
    if course.theory_hours > 0:
        hour_parts.append(f"理论 {course.theory_hours:g}")
    if course.experiment_hours > 0:
        hour_parts.append(f"实验 {course.experiment_hours:g}")
    if course.computer_hours > 0:
        hour_parts.append(f"上机 {course.computer_hours:g}")
    if course.practice_hours > 0:
        hour_parts.append(f"实践 {course.practice_hours:g}")
    if hour_parts:
        lines.append("学时    " + " / ".join(hour_parts))
    if course.assessment_type:
        lines.append(f"考核    {course.assessment_type}")
    if course.description:
        lines.append(f"简介    {course.description}")
    return "\n".join(lines)


def sanitize_filename(name):
    """移除 Windows 文件名中不允许的字符，避免导出失败。"""
    bad_chars = '\\/:*?"<>|'
    cleaned = str(name or "").strip()
    for ch in bad_chars:
        cleaned = cleaned.replace(ch, "_")
    return cleaned or "export"


def export_schedule_xlsx(parent, sections, default_name):
    """使用 openpyxl 将当前学期课表导出为 Excel 文件。"""
    safe_name = sanitize_filename(default_name)
    filename, _ = QtW.QFileDialog.getSaveFileName(
        parent, "导出课表", safe_name, "Excel (*.xlsx)"
    )
    if not filename:
        return False, ""
    if not filename.lower().endswith(".xlsx"):
        filename += ".xlsx"

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "周课表"
    ws.append(["节次", *DAYS])
    grid = [["" for _ in range(7)] for _ in range(12)]
    for section in sections:
        for day, start_p, end_p, room in section.slots:
            if not (0 <= day < 7):
                continue
            text = f"{section.course.name} ({section.number}班)\n{section.teacher} · {room}"
            for period in range(max(1, start_p), min(12, end_p) + 1):
                if grid[period - 1][day]:
                    grid[period - 1][day] += "\n---\n" + text
                else:
                    grid[period - 1][day] = text
    for period_idx, row in enumerate(grid, start=1):
        ws.append([f"第{period_idx:02d}节", *row])

    ws_list = wb.create_sheet("课程明细")
    ws_list.append(["课程编号", "课程名称", "班号", "教师", "学分", "上课时间", "教室"])
    for section in sections:
        times = " / ".join(f"{DAYS[d]} {s}-{e}节" for d, s, e, _ in section.slots)
        rooms = " / ".join(r for _, _, _, r in section.slots)
        ws_list.append([
            section.course.code, section.course.name, section.number,
            section.teacher, section.course.credits, times, rooms,
        ])
    try:
        wb.save(filename)
    except OSError as exc:
        return False, f"导出失败（请检查文件是否正被占用）：{exc}"
    return True, f"课表已导出：{filename}"


class ChangePasswordDialog(QtW.QDialog):
    """三端通用的修改密码弹窗。"""

    def __init__(self, parent, data):
        super().__init__(parent)
        self.data = data
        self.setWindowTitle("修改密码")
        self.setMinimumWidth(380)
        form = QtW.QFormLayout(self)
        form.setContentsMargins(20, 18, 20, 18)
        form.setSpacing(10)
        self.old_password = QtW.QLineEdit()
        self.new_password = QtW.QLineEdit()
        self.confirm_password = QtW.QLineEdit()
        for field in (self.old_password, self.new_password, self.confirm_password):
            field.setEchoMode(QtW.QLineEdit.Password)
        self.error = QtW.QLabel()
        self.error.setObjectName("label_error")
        form.addRow("原密码", self.old_password)
        form.addRow("新密码", self.new_password)
        form.addRow("确认新密码", self.confirm_password)
        form.addRow(self.error)
        form.addRow(group(button("取消", self.reject), button("保存", self.save, "primary")))

    def save(self):
        old_pwd = self.old_password.text()
        new_pwd = self.new_password.text()
        confirm_pwd = self.confirm_password.text()
        if not old_pwd or not new_pwd:
            self.error.setText("请填写原密码和新密码。")
            return
        if new_pwd != confirm_pwd:
            self.error.setText("两次输入的新密码不一致。")
            return
        ok, message = self.data.change_password(old_pwd, new_pwd)
        if not ok:
            self.error.setText(message)
            return
        self.accept()


class RoleWindow(QtW.QWidget):
    logged_out = QtC.pyqtSignal()

    def __init__(self, data, role, pages):
        super().__init__()
        self.setupUi(self)
        self.data = data
        self.label_badge.setText("本地数据库")
        self.role = role
        self.pages = pages
        self.account = data.account
        self.name, self.identity, self.unit = data.users[self.account]
        self.label_name.setText(self.name)
        self.label_number.setText(self.account)
        self.label_avatar.setText(self.name[0])
        self.label_avatar.setAlignment(Qt.AlignCenter)
        self.label_avatar.setFixedSize(36, 36)
        self.label_badge.setAlignment(Qt.AlignCenter)
        self.label_badge.setFixedHeight(26)
        # 团队信息不在界面展示：隐藏侧边栏团队块，保留控件定义以遵守 generated 禁改。
        self.label_team.hide()
        self.label_members.hide()
        self.combo_semester.addItems(TERMS)
        self.combo_semester.setCurrentIndex(data.term-1)
        self.combo_semester.currentIndexChanged.connect(self.refresh)
        self.btn_logout.setIcon(icon("logout"))
        self.btn_logout.clicked.connect(self.close)
        aliases = {"classes": "plan", "roster": "users", "terms": "schedule", "catalog": "plan"}
        for key in pages:
            btn = getattr(self, "btn_" + key)
            normal = icon(aliases.get(key, key))
            normal.addPixmap(icon(aliases.get(key, key), "#00489b").pixmap(40), QtG.QIcon.Normal, QtG.QIcon.On)
            btn.setIcon(normal)
            btn.setIconSize(QtC.QSize(20, 20))
            btn.setText("  " + btn.text())
            btn.clicked.connect(lambda checked, k=key: self.go(k))
        self.btn_logout.setText("  退出登录")
        style(self)
        self.frame_sidebar.setFixedWidth(166)
        self.layout_sidebar.setContentsMargins(10, 14, 10, 10)
        self.layout_sidebar.setSpacing(4)
        self.layout_panel.setContentsMargins(12, 10, 12, 6)
        self.layout_stats.setSpacing(28)
        self.combo_semester.setMinimumWidth(146)
        for page in range(self.stack.count()):
            self.stack.widget(page).layout().setSpacing(9)

        # 筛选栏或表单过宽时仅滚动内容区，保留导航和学期选择。
        scroll = QtW.QScrollArea()
        scroll.setFrameShape(QtW.QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.frame_panel)
        self.layout_main.addWidget(scroll, 1)
        self.setMinimumSize(760, 460)
        fit_screen(self, 1100, 690)

    def resizeEvent(self, event):
        compact = self.height() < 700 or self.width() < 1050
        self.frame_summary.setFixedHeight(74 if compact else 100)
        self.layout_stats.setContentsMargins(18, 8, 14, 8)
        margin = 12 if compact else 20
        self.layout_main.setContentsMargins(margin, margin, margin, margin)
        self.layout_main.setSpacing(8 if compact else 14)
        super().resizeEvent(event)

    @property
    def term(self):
        return self.combo_semester.currentIndex() + 1

    def go(self, key):
        btn = getattr(self, "btn_" + key)
        btn.setChecked(True)
        self.label_title.setText(btn.text().strip())
        self.stack.setCurrentWidget(getattr(self, "page_" + key))
        self.refresh()

    def refresh(self):
        self.feedback("")
        self.summary()
        key = self.stack.currentWidget().objectName()[5:]
        getattr(self, "show_" + key)()

    def stats(self, *values):
        for i, (key, value) in enumerate(values, 1):
            getattr(self, f"label_key{i}").setText(key)
            getattr(self, f"label_value{i}").setText(str(value))

    def feedback(self, message, error=False):
        success_words = ("成功", "已保存", "已更新", "已删除", "已导出", "已开放", "已关闭", "已重置", "已确认")
        is_success = bool(message and not error and any(word in message for word in success_words))
        if error:
            self.label_feedback.setStyleSheet("color:#c0392b; font-weight:bold;")
        elif is_success:
            self.label_feedback.setStyleSheet("color:#087963; font-weight:bold;")
        else:
            self.label_feedback.setStyleSheet("")
        self.label_feedback.setText(message)
        self.label_feedback.setToolTip(message)
        if (error or is_success) and self.isVisible():
            self.show_toast(message, error=error)

    def show_toast(self, message, error=False, duration_ms=2600):
        """在窗口顶部居中显示醒目的轻量提示条，无需手动点确定。"""
        if not hasattr(self, "_toast_label"):
            self._toast_label = QtW.QLabel(self)
            self._toast_label.setAlignment(Qt.AlignCenter)
            self._toast_label.setAttribute(Qt.WA_TransparentForMouseEvents)
            self._toast_timer = QtC.QTimer(self)
            self._toast_timer.setSingleShot(True)
            self._toast_timer.timeout.connect(self._toast_label.hide)

        if error:
            style_css = (
                "background:#fdecef; color:#b42336; border:1px solid #f5c2c7;"
                "border-radius:10px; padding:9px 20px; font-size:14px; font-weight:bold;"
            )
        else:
            style_css = (
                "background:#def6ed; color:#087963; border:1px solid #9edec4;"
                "border-radius:10px; padding:9px 20px; font-size:14px; font-weight:bold;"
            )
        self._toast_label.setStyleSheet(style_css)
        self._toast_label.setText(message)
        self._toast_label.setMaximumWidth(max(220, self.width() - 80))
        self._toast_label.setMinimumWidth(0)
        self._toast_label.setWordWrap(True)
        self._toast_label.adjustSize()
        x = max(16, (self.width() - self._toast_label.width()) // 2)
        self._toast_label.move(x, 18)
        self._toast_label.raise_()
        self._toast_label.show()
        self._toast_timer.start(duration_ms)

    def show_profile(self):
        setup(self.table_profile, ["项目", "个人信息"], [160, 0])
        for title, value in zip(["姓名", "账号", "身份", "所属单位 / 班级"],
                                [self.name, self.account, self.identity, self.unit]):
            append(self.table_profile, title, value)
        if not hasattr(self, "btn_change_password"):
            self.btn_change_password = button("修改密码", self.open_change_password, "primary")
            self.page_profile.layout().addWidget(self.btn_change_password, 0, Qt.AlignLeft)
        self.feedback("请核对个人资料，或点击下方按钮修改密码。")

    def open_change_password(self):
        dialog = ChangePasswordDialog(self, self.data)
        if dialog.exec_():
            self.feedback("密码修改成功，下次登录请使用新密码。")
        dialog.deleteLater()

    def timetable(self, sections):
        table = self.table_schedule
        table.clearSpans()
        setup(table, DAYS, [0]*7, 38)
        table.setRowCount(12)
        table.setVerticalHeaderLabels([f"{i:02}" for i in range(1, 13)])
        table.verticalHeader().show()
        table.verticalHeader().setSectionResizeMode(QtW.QHeaderView.Stretch)
        table.verticalHeader().setMinimumSectionSize(34)
        table.setShowGrid(True)
        colors = ["#e8f0fa", "#d9e7f7", "#fff4d6", "#e3ecf8", "#f0f5fc"]
        # 合并共用格子的上课时段，避免多门课的 span 互相覆盖。
        blocks = []
        periods = []
        for i, section in enumerate(sections):
            for day, start, end, room in section.slots:
                periods.append((day, start, end, i, room))
        for day, start, end, i, room in sorted(periods):
            if blocks and blocks[-1][0] == day and blocks[-1][2] >= start:
                blocks[-1][2] = max(blocks[-1][2], end)
                blocks[-1][3].append(sections[i])
            else:
                blocks.append([day, start, end, [sections[i]], room, colors[i % len(colors)]])
        for day, start, end, classes, room, color in blocks:
            if end > start:
                table.setSpan(start-1, day, end-start+1, 1)
            title = classes[0].course.name + ("\n" + room if end > start else "")
            if len(classes) > 1:
                title, color = f"{len(classes)} 个时段重叠", "#ffdddd"
            item = QtW.QTableWidgetItem()
            item.setToolTip("\n\n".join(map(describe, classes)))
            item.setData(Qt.UserRole, classes)
            table.setItem(start-1, day, item)
            tile = QtW.QLabel(title)
            tile.setWordWrap(True)
            tile.setAlignment(Qt.AlignCenter)
            tile.setAttribute(Qt.WA_TransparentForMouseEvents)
            tile.setStyleSheet(f"background:{color};color:#00489b;border-radius:7px;"
                               "margin:2px;font-size:13px;font-weight:bold;")
            table.setCellWidget(start-1, day, tile)
        self.feedback("点击课程查看教学班详情" if sections else "本学期暂无课程安排")

    def schedule_details(self, item):
        if item.data(Qt.UserRole):
            QtW.QMessageBox.information(self, "教学班详情", item.toolTip())

    def closeEvent(self, event):
        self.logged_out.emit()
        super().closeEvent(event)
