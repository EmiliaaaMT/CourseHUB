"""启动数据库版。在 AI_workspace 下运行 python -m windows。"""
import sys

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from .login_window import LoginWindow

if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    QApplication.setAttribute(Qt.AA_DisableWindowContextHelpButton)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    login = LoginWindow()
    login.show()
    sys.exit(app.exec_())
