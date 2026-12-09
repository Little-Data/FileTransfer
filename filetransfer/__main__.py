"""入口：python -m filetransfer 启动。"""
import sys


def main() -> int:
    from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

    from .window import ToolWindow

    app = QApplication(sys.argv)
    win = ToolWindow()
    # 启动时不显示主界面（设置默认关）；无托盘的环境强制显示，否则无法进入
    if not win.cfg["start_hidden"] or not QSystemTrayIcon.isSystemTrayAvailable():
        win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
