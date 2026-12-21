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
    return (f"{course.name}  ·  {section.number} 班\n{course.code}   {course.category}   "
            f"{course.credits:g} 学分\n\n教师    {section.teacher}\n{slots}\n"
            f"已选    {section.enrolled} / {section.capacity} 人\n"
            f"先修    {course.prerequisite or '无'}")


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
        self.label_feedback.setStyleSheet("color:#c0392b" if error else "")
        self.label_feedback.setText(message)
        self.label_feedback.setToolTip(message)

    def show_profile(self):
        setup(self.table_profile, ["项目", "个人信息"], [160, 0])
        for title, value in zip(["姓名", "账号", "身份", "所属单位 / 班级"],
                                [self.name, self.account, self.identity, self.unit]):
            append(self.table_profile, title, value)
        self.feedback("请核对个人资料。")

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
