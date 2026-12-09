"""可拖出的文件列表：左键拖出（按修饰键可带样式），Ctrl+V 粘贴，右键菜单。"""
import html as _html
import os
import re
import sys

from PyQt6.QtCore import QMimeData, QProcess, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QCursor, QDrag, QKeySequence
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QListWidget,
    QListWidgetItem,
    QMenu,
)

from .storage import Entry

# 设置里可选的拖出样式修饰键
MODIFIER_FLAGS = {
    "ctrl": Qt.KeyboardModifier.ControlModifier,
    "alt": Qt.KeyboardModifier.AltModifier,
    "shift": Qt.KeyboardModifier.ShiftModifier,
}

_TRAILING_BR = re.compile(r"(?:\s*<br\s*/?>)+\s*$", re.IGNORECASE)


def _clean_html(h: str) -> str:
    """去掉末尾 <br>/换行"""
    return _TRAILING_BR.sub("", h).rstrip()


def mime_for(entries, styled: bool = False) -> QMimeData:
    """按条目类型生成拖出 MIME。
    styled=False：文件/文件夹 → uri 列表，文字 → 纯文本。
    styled=True（按住修饰键）：全部按文本拖出——文件/文件夹给出路径；
    文字带样式时附带 HTML。
    """
    entries = list(entries)
    mime = QMimeData()
    if styled:
        mime.setText("\n".join(e.value for e in entries).rstrip("\n"))
        if any(e.kind == "text" and e.html for e in entries):
            blocks = [
                _clean_html(e.html)
                or _html.escape(e.value.rstrip("\n")).replace("\n", "<br>")
                for e in entries
            ]
            mime.setHtml("\n".join(blocks))
        return mime
    urls = [QUrl.fromLocalFile(e.value) for e in entries if e.kind in ("file", "dir")]
    texts = [e.value for e in entries if e.kind == "text"]
    if urls:
        mime.setUrls(urls)
    if texts:
        mime.setText("\n".join(texts).rstrip("\n"))
    return mime


def text_mime(entries, styled: bool) -> QMimeData:
    """仅文字条目的剪贴板 MIME（右键复制用）。"""
    return mime_for([e for e in entries if e.kind == "text"], styled)


def entry_label(e: Entry) -> str:
    """显示标签：多个标签合并为一个方括号，如 [已固定，文字]。"""
    tags = []
    if e.pinned:
        tags.append("已固定")
    if e.kind == "text":
        tags.append("文字")
    prefix = f"[{'，'.join(tags)}] " if tags else ""
    if e.kind != "text":
        return prefix + e.value
    lines = [ln for ln in e.value.splitlines() if ln.strip()]
    first = lines[0] if lines else "(空白)"
    return prefix + (first[:50] + ("…" if len(first) > 50 else ""))


class DragOutList(QListWidget):
    pasteRequested = pyqtSignal()  # Ctrl+V，由窗口处理剪贴板
    pinRequested = pyqtSignal()  # 右键“固定/取消固定”
    reorderRequested = pyqtSignal()  # 右键“调整顺序”
    dragCopied = pyqtSignal(object)  # 拖出成功，携带条目（窗口按设置复制到剪贴板）
    draggedOut = pyqtSignal(object)  # 拖出成功，携带条目列表

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.drag_modifier = "shift"  # 拖出带样式所需的修饰键（设置可改）
        self.modifier_mode = "hold"  # 触发方式："hold" 按住 / "lock" 状态锁定
        self.mod_locked = False  # 状态锁定模式下的当前状态
        self.remove_after_drag = False  # 拖出成功后由窗口移除（设置可开）
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        act_paste = QAction("粘贴", self)
        act_paste.setShortcut(QKeySequence.StandardKey.Paste)
        act_paste.triggered.connect(lambda: self.pasteRequested.emit())
        self.addAction(act_paste)
        self._press_pos = None

    def set_entries(self, entries) -> None:
        self.clear()
        for e in entries:
            item = QListWidgetItem(entry_label(e))
            item.setData(Qt.ItemDataRole.UserRole, e)
            item.setToolTip(e.value if e.kind != "text" else e.value[:500])
            if e.kind != "text" and not os.path.exists(e.value):
                item.setForeground(QColor(220, 0, 0))  # 文件/文件夹已不存在
            self.addItem(item)

    def selected_entries(self) -> list[Entry]:
        return [i.data(Qt.ItemDataRole.UserRole) for i in self.selectedItems()]

    # ---- 右键菜单 ----

    def _context_menu(self, pos) -> None:
        item = self.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():  # 右键未选中项时改为单选它
            self.clearSelection()
            item.setSelected(True)
        entries = self.selected_entries()
        has_path = any(e.kind != "text" for e in entries)
        has_text = any(e.kind == "text" for e in entries)
        menu = QMenu(self)
        if has_path:
            act_open = menu.addAction("打开所在位置")
            act_open.triggered.connect(self._open_location)
            act_copy = menu.addAction("复制")
            act_copy.triggered.connect(self._copy)
            act_copy_path = menu.addAction("复制路径为文本")
            act_copy_path.triggered.connect(self._copy_path_text)
        if has_text:
            if has_path:
                menu.addSeparator()
            act_plain = menu.addAction("复制为纯文本")
            act_styled = menu.addAction("带样式复制")
            act_plain.triggered.connect(self._copy_plain)
            act_styled.triggered.connect(self._copy_styled)
        menu.addSeparator()
        act_pin = menu.addAction("取消固定" if all(e.pinned for e in entries) else "固定")
        act_pin.triggered.connect(lambda: self.pinRequested.emit())
        act_reorder = menu.addAction("调整顺序")
        act_reorder.triggered.connect(lambda: self.reorderRequested.emit())
        menu.exec(self.mapToGlobal(pos))

    def _open_location(self) -> None:
        """在系统文件管理器中打开条目所在位置"""
        paths = [e.value for e in self.selected_entries() if e.kind != "text"]
        if not paths:
            return
        p = paths[0]
        if sys.platform == "win32":
            QProcess.startDetached("explorer", ["/select,", p])
        elif sys.platform == "darwin":
            QProcess.startDetached("open", ["-R", p])
        else:
            # Linux：优先 D-Bus FileManager1 定位并选中，不可用则打开父目录
            proc = QProcess()
            proc.start(
                "dbus-send",
                [
                    "--session",
                    "--print-reply",
                    "--dest=org.freedesktop.FileManager1",
                    "--type=method_call",
                    "/org/freedesktop/FileManager1",
                    "org.freedesktop.FileManager1.ShowItems",
                    f"array:string:{p}",
                    "string:",
                ],
            )
            if not (proc.waitForFinished(800) and proc.exitCode() == 0):
                proc.kill()
                QProcess.startDetached("xdg-open", [os.path.dirname(p) or "."])

    def _copy(self) -> None:
        entries = self.selected_entries()
        if not entries:
            return
        QApplication.clipboard().setMimeData(mime_for(entries))

    def _copy_path_text(self) -> None:
        """文件/文件夹的完整路径复制为纯文本（多选按行合并）。"""
        paths = [e.value for e in self.selected_entries() if e.kind != "text"]
        QApplication.clipboard().setText("\n".join(paths))

    def _copy_plain(self) -> None:
        QApplication.clipboard().setMimeData(text_mime(self.selected_entries(), False))

    def _copy_styled(self) -> None:
        QApplication.clipboard().setMimeData(text_mime(self.selected_entries(), True))

    def keyPressEvent(self, e) -> None:
        """Ctrl+C 复制条目原文。"""
        
        if (
            e.key() == Qt.Key.Key_C
            and e.modifiers() & Qt.KeyboardModifier.ControlModifier
            and not e.isAutoRepeat()
        ):
            self._copy()
            e.accept()
            return
        super().keyPressEvent(e)

    # ---- 拖出 ----

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if (
            e.buttons() & Qt.MouseButton.LeftButton
            and self._press_pos is not None
            and self.itemAt(self._press_pos) is not None
            and (e.position().toPoint() - self._press_pos).manhattanLength()
            > QApplication.startDragDistance()
        ):
            self._start_drag()
            return
        super().mouseMoveEvent(e)

    def _styled_drag(self) -> bool:
        """本次拖出是否带样式/按路径文本。

        状态锁定模式只看标志位；
        按住模式实时读取键盘修饰键。
        """
        if self.modifier_mode == "lock":
            return self.mod_locked
        flag = MODIFIER_FLAGS.get(self.drag_modifier, Qt.KeyboardModifier.ShiftModifier)
        return bool(QApplication.keyboardModifiers() & flag)

    def _start_drag(self) -> None:
        entries = self.selected_entries()
        self._press_pos = None
        if not entries:
            return
        styled = self._styled_drag()
        drag = QDrag(self)
        drag.setMimeData(mime_for(entries, styled=styled))
        # 只声明 CopyAction：防止目标程序（如资源管理器）把原文件移走造成数据丢失
        action = drag.exec(Qt.DropAction.CopyAction)
        if self._is_drag_out(action):
            self.dragCopied.emit(entries)  # 是否复制由窗口按设置决定
            if self.remove_after_drag:
                self.draggedOut.emit(entries)

    def _is_drag_out(self, action, cursor_pos=None) -> bool:
        """拖出成功且落点不在本窗口内：拖回窗口、原地小距离拖动都不算拖出。"""
        if action == Qt.DropAction.IgnoreAction:
            return False
        pos = QCursor.pos() if cursor_pos is None else cursor_pos
        return not self.window().frameGeometry().contains(pos)

    def _should_remove_after_drag(self, action, cursor_pos=None) -> bool:
        """是否应在拖出后移除条目（在“真拖出”判定上叠加设置开关）。"""
        return self.remove_after_drag and self._is_drag_out(action, cursor_pos)
