"""贴边收起：窗口贴近屏幕边缘时吸附，鼠标离开后滑出只留一条边，靠近时滑回。"""
import time

from PyQt6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QTimer
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import QApplication


class EdgeSnap(QObject):
    STRIP = 6  # 收起后露出的宽度(px)
    THRESHOLD = 60  # 判定贴边的距离(px)
    HIDE_DELAY = 1.5  # 鼠标离开多久后收起(秒)

    def __init__(self, window, threshold: int = 60, hide_delay: float = 1.5) -> None:
        super().__init__(window)
        self.win = window
        self.enabled = True
        self.THRESHOLD = threshold  # 实例属性，可由设置覆盖
        self.HIDE_DELAY = hide_delay
        self.edge: str | None = None  # "left" | "right" | "top" | "bottom"
        self.hidden = False
        self._last_active = 0.0
        self._anim = QPropertyAnimation(window, b"pos", window)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        # 贴边判定做 200ms 防抖：拖动/缩放停下后再吸附
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self._check_snap)
        self._timer = QTimer(self)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._maybe_hide)
        window.installEventFilter(self)

    # ---- 事件 ----

    def eventFilter(self, obj, e) -> bool:
        if not self.enabled:
            return False
        t = e.type()
        if t in (QEvent.Type.Move, QEvent.Type.Resize) and not self.hidden:
            self._debounce.start()
        elif t == QEvent.Type.Enter:
            self._last_active = time.monotonic()
            if self.hidden:
                self._restore()
        # 注意：不监听 WindowActivate——双击打开的文件关闭后焦点回到本窗口，
        # 若在此恢复会把收起的窗口意外拉出；鼠标靠近边条即可弹出
        return False

    def set_enabled(self, on: bool) -> None:
        """开关贴边收起；关闭时立即恢复已收起的窗口。"""
        self.enabled = on
        if not on:
            self._debounce.stop()
            self._timer.stop()
            if self.hidden:
                self._restore()
            self.edge = None

    # ---- 吸附 ----

    def _check_snap(self) -> None:
        if (
            not self.enabled
            or self.hidden
            or self.win.isMaximized()
            or self.win.isMinimized()
        ):
            return
        f = self.win.frameGeometry()
        a = self.win.screen().availableGeometry()
        dists = {
            "left": f.left() - a.left(),
            "right": a.right() - f.right(),
            "top": f.top() - a.top(),
            "bottom": a.bottom() - f.bottom(),
        }
        edge = min(dists, key=lambda k: abs(dists[k]))
        if abs(dists[edge]) <= self.THRESHOLD:
            self.edge = edge
            self._last_active = time.monotonic()
            self._slide(self._shown_topleft(f, a, edge))
            self._timer.start()
        else:
            self.edge = None
            self._timer.stop()

    # ---- 收起 / 弹出 ----

    def _maybe_hide(self) -> None:
        if not self.enabled or self.edge is None or self.win.isMinimized():
            return
        if QApplication.activeModalWidget() is not None:  # 文件对话框等打开时不收起
            return
        inside = self.win.frameGeometry().contains(QCursor.pos())
        if self.hidden:
            if inside:
                self._restore()
            return
        if inside or time.monotonic() - self._last_active < self.HIDE_DELAY:
            return
        self.hidden = True
        a = self.win.screen().availableGeometry()
        self._slide(self._hidden_topleft(self.win.frameGeometry(), a, self.edge))

    def _restore(self) -> None:
        self.hidden = False
        self._last_active = time.monotonic()
        a = self.win.screen().availableGeometry()
        self._slide(self._shown_topleft(self.win.frameGeometry(), a, self.edge))

    # ---- 几何 ----

    @staticmethod
    def _shown_topleft(f, a, edge: str) -> QPoint:
        """窗口完整贴在屏幕可用区边缘时的 frame 左上角。"""
        if edge == "left":
            return QPoint(a.left(), f.top())
        if edge == "right":
            return QPoint(a.right() - f.width() + 1, f.top())
        if edge == "top":
            return QPoint(f.left(), a.top())
        return QPoint(f.left(), a.bottom() - f.height() + 1)

    def _hidden_topleft(self, f, a, edge: str) -> QPoint:
        """窗口收起（只露 STRIP 像素）时的 frame 左上角。"""
        if edge == "left":
            return QPoint(a.left() - f.width() + self.STRIP, f.top())
        if edge == "right":
            return QPoint(a.right() - self.STRIP + 1, f.top())
        if edge == "top":
            return QPoint(f.left(), a.top() - f.height() + self.STRIP)
        return QPoint(f.left(), a.bottom() - self.STRIP + 1)

    def _slide(self, frame_topleft: QPoint) -> None:
        # QWidget.move 用的是客户区坐标，frame 与客户区的偏移需换算
        offset = self.win.frameGeometry().topLeft() - self.win.pos()
        self._anim.stop()
        self._anim.setStartValue(self.win.pos())
        self._anim.setEndValue(frame_topleft - offset)
        self._anim.start()
