"""工具主窗口：拖入/粘贴/按钮添加，分类标签，双击打开/编辑，拖出到其它软件。"""
import os
import tempfile

from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR, QEvent, Qt, QUrl, QTimer
from PyQt6.QtGui import QDesktopServices, QIcon, QImage, QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from . import __version__, settings
from .filelist import DragOutList, entry_label, mime_for, text_mime
from .snap import EdgeSnap
from .storage import STAGE_DIR, StagedStore, load_pinned, save_pinned

TABS = ("全部", "文件", "文件夹", "文字")
KINDS = (None, "file", "dir", "text")  # 与 TABS 一一对应
MODIFIER_KEYS = ["ctrl", "alt", "shift"]  # 与设置下拉框一一对应


def _image_of(md):
    """取拖拽中的位图：兼容 application/x-qt-image 与只给 image/png 等格式的来源（办公/聊天软件）。"""
    for fmt in md.formats():
        if fmt == "application/x-qt-image" or fmt.startswith("image/"):
            data = bytes(md.data(fmt))
            if data:
                img = QImage()
                if img.loadFromData(data):
                    return img
    return None


class ToolWindow(QMainWindow):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("文件中转站")
        self.setWindowIcon(QIcon(settings.icon_path()))
        self.cfg = settings.load()
        self.setWindowFlag(
            Qt.WindowType.WindowStaysOnTopHint, self.cfg["always_on_top"]
        )
        self.resize(460, 340)
        self.setMinimumSize(280, 200)

        self.store = StagedStore()
        self.store.restore(load_pinned())  # 启动时恢复固定项
        self.listw = DragOutList()
        self.listw.drag_modifier = self.cfg["drag_modifier"]
        self.listw.modifier_mode = self.cfg["modifier_mode"]
        self.listw.remove_after_drag = self.cfg["remove_on_drag_out"]
        self.listw.itemDoubleClicked.connect(self._open_item)
        self.listw.pasteRequested.connect(self._paste_clipboard)
        self.listw.pinRequested.connect(self._toggle_pin)
        self.listw.reorderRequested.connect(self._open_reorder)
        self.listw.dragCopied.connect(self._on_drag_copied)
        self.listw.draggedOut.connect(self._on_dragged_out)

        self.tabs = QTabBar()
        for name in TABS:
            self.tabs.addTab(name)
        self.tabs.currentChanged.connect(lambda _: self._refresh())

        btn_add_files = QPushButton("添加文件…")
        btn_add_dir = QPushButton("添加文件夹…")
        btn_remove = QPushButton("移除选中")
        btn_clear = QPushButton("清空")
        btn_settings = QPushButton("设置")
        btn_add_files.clicked.connect(self._pick_files)
        btn_add_dir.clicked.connect(self._pick_dir)
        btn_remove.clicked.connect(self.remove_selected)
        btn_clear.clicked.connect(self.clear_all)
        btn_settings.clicked.connect(self._open_settings)

        top = QHBoxLayout()
        for b in (btn_add_files, btn_add_dir, btn_remove, btn_clear):
            top.addWidget(b)
        top.addStretch(1)
        top.addWidget(btn_settings)

        self._count = QLabel()
        self._mod_locked = False
        self._mod_state = QLabel()
        self._mod_state.setVisible(self.cfg["modifier_mode"] == "lock")
        self._update_mod_state()
        paste_hint = QKeySequence(QKeySequence.StandardKey.Paste).toString(
            QKeySequence.SequenceFormat.NativeText
        )
        bottom = QHBoxLayout()
        bottom.addWidget(self._count)
        bottom.addStretch(1)
        bottom.addWidget(QLabel(f"按住条目拖动即可拖出，双击打开，{paste_hint} 粘贴"))
        bottom.addWidget(self._mod_state)  # 状态锁定模式下靠右固定显示

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addLayout(top)
        lay.addWidget(self.tabs)
        lay.addWidget(self.listw, 1)
        lay.addLayout(bottom)
        self.setCentralWidget(central)

        self.snap = EdgeSnap(
            self,
            threshold=self.cfg["snap_threshold"],
            hide_delay=self.cfg["hide_delay"],
        )
        self.snap.set_enabled(self.cfg["edge_snap"])
        self.setAcceptDrops(True)
        self._init_tray()
        self._refresh()

    # ---- 托盘 ----

    def _init_tray(self) -> None:
        menu = QMenu()
        act_show = menu.addAction("显示主界面")
        act_settings = menu.addAction("设置")
        act_quit = menu.addAction("退出")
        act_show.triggered.connect(self.show_main)
        act_settings.triggered.connect(self._open_settings)
        act_quit.triggered.connect(self._quit)
        self._tray_menu = menu
        self.tray = QSystemTrayIcon(QIcon(settings.icon_path()), self)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_main()

    def show_main(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def _quit(self) -> None:
        """退出：先走 closeEvent 做退出清理，再显式退出事件循环。

        窗口处于隐藏状态（最小化到托盘 / 启动不显示）时 close() 不会触发
        lastWindowClosed，若不显式 quit 会残留后台进程。
        """
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    # ---- 最小化到托盘 ----

    def changeEvent(self, e) -> None:
        if (
            e.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and self.cfg["minimize_to_tray"]
        ):
            QTimer.singleShot(0, self.hide)  # 等最小化动画结束再隐藏
        super().changeEvent(e)

    # ---- 状态锁定 ----

    def keyPressEvent(self, e) -> None:
        """状态锁定：按一次修饰键=按住，再按一次=未按（忽略自动重复）。

        """
        codes = {
            "ctrl": Qt.Key.Key_Control,
            "alt": Qt.Key.Key_Alt,
            "shift": Qt.Key.Key_Shift,
        }
        if (
            self.cfg["modifier_mode"] == "lock"
            and not e.isAutoRepeat()
            and e.key() == codes.get(self.listw.drag_modifier)
        ):
            self._mod_locked = not self._mod_locked
            self.listw.mod_locked = self._mod_locked
            self._update_mod_state()
        super().keyPressEvent(e)

    def _update_mod_state(self) -> None:
        """底部右侧状态文本：状态锁定：按住 / 未按（按住模式下隐藏、文本清空）。"""
        if self.cfg["modifier_mode"] == "lock":
            self._mod_state.setText(
                "状态锁定：按住" if self._mod_locked else "状态锁定：未按"
            )
        else:
            self._mod_state.setText("")

    # ---- 添加 ----

    def add_paths(self, paths) -> None:
        paths = [p for p in paths if p]
        added = self.store.add_paths(paths)
        self._refresh()
        self._report(len(added), len(paths))

    def add_text(self, text: str, html: str = "") -> None:
        if not text.strip():
            return
        added = self.store.add_text(text, html)
        self._refresh()
        self._report(len(added), 1)

    def _report(self, added: int, attempted: int) -> None:
        msg = f"新增 {added} 项"
        skipped = attempted - added
        if skipped:
            msg += f"，跳过 {skipped} 项（已暂存过）"
        self.statusBar().showMessage(msg, 4000)

    def _pick_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "选择文件")
        if files:
            self.add_paths(files)

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if d:
            self.add_paths([d])

    # ---- 移除 / 清空 / 固定 / 顺序 ----

    def remove_selected(self) -> None:
        n = self.store.remove(self.listw.selected_entries())
        if n:
            save_pinned(self.store.pinned_entries())  # 被移除的固定项同步 list.json
            self._refresh()
            self.statusBar().showMessage(f"已移除 {n} 项", 4000)

    def clear_all(self) -> None:
        before = len(self.store)
        self.store.clear()
        self._refresh()
        removed = before - len(self.store)
        msg = f"已清空 {removed} 项"
        if len(self.store):
            msg += "，固定项保留"
        self.statusBar().showMessage(msg, 4000)

    def _toggle_pin(self) -> None:
        entries = self.listw.selected_entries()
        pin = not all(e.pinned for e in entries)
        n = self.store.set_pinned(entries, pin)
        save_pinned(self.store.pinned_entries())
        self._refresh()
        self.statusBar().showMessage(f"{'已固定' if pin else '已取消固定'} {n} 项", 4000)

    def _on_dragged_out(self, entries) -> None:
        """拖出成功后按设置移除条目；固定项除外。"""
        if not self.cfg["remove_on_drag_out"]:
            return
        victims = [e for e in entries if not e.pinned]
        n = self.store.remove(victims)
        if n:
            self._refresh()
            self.statusBar().showMessage(f"已移除拖出的 {n} 项", 4000)

    def _on_drag_copied(self, entries) -> None:
        """拖出后自动复制到剪贴板：文件同右键“复制”，文字为“带样式复制”。"""
        if not self.cfg["auto_copy_on_drag"]:
            return
        mime = mime_for(entries)
        styled = text_mime(entries, styled=True)
        if styled.hasHtml():
            mime.setHtml(styled.html())
        QApplication.clipboard().setMimeData(mime)

    def _open_reorder(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("调整顺序")
        dlg.resize(380, 440)
        lst = QListWidget()
        for e in self.store.entries():
            item = QListWidgetItem(entry_label(e))
            item.setData(Qt.ItemDataRole.UserRole, e)
            lst.addItem(item)

        def move(step: int) -> None:
            row = lst.currentRow()
            new = row + step
            if row < 0 or not 0 <= new < lst.count():
                return
            item = lst.takeItem(row)
            lst.insertItem(new, item)
            lst.setCurrentRow(new)

        btn_up = QPushButton("上移")
        btn_down = QPushButton("下移")
        btn_up.clicked.connect(lambda: move(-1))
        btn_down.clicked.connect(lambda: move(1))
        nav = QHBoxLayout()
        nav.addWidget(btn_up)
        nav.addWidget(btn_down)
        nav.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay = QVBoxLayout(dlg)
        lay.addWidget(lst, 1)
        lay.addLayout(nav)
        lay.addWidget(buttons)
        if dlg.exec():
            ordered = [lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lst.count())]
            self.store.set_order(ordered)
            save_pinned(self.store.pinned_entries())  # 固定项顺序一并保存
            self._refresh()
            self.statusBar().showMessage("顺序已更新", 4000)

    # ---- 拖入 / 粘贴（共用同一条转换链路） ----

    def ingest(self, md) -> bool:
        """把拖入/粘贴的 MIME 转成条目；返回是否识别到内容。"""
        paths, links = [], []
        for u in md.urls():
            if u.isLocalFile():
                paths.append(u.toLocalFile())
            else:
                links.append(u.toString())  # 浏览器链接/图片暂存为文字 URL
        if paths:
            self.add_paths(paths)
        if links:
            self.add_text("\n".join(links), md.html())
        if not paths and not links:
            img = _image_of(md)
            if img is not None:
                self._add_image(img)
            elif md.hasText():
                text = md.text().strip()
                # 部分软件只提供纯文本路径：仅“已存在的绝对路径”按文件处理；
                # 裸文件名（在其它软件里复制的名称）绝不按相对路径解析，一律作文字
                if (
                    "\n" not in text
                    and os.path.isabs(text)
                    and os.path.exists(text)
                ):
                    self.add_paths([text])
                else:
                    self.add_text(md.text(), md.html())  # 保留原始样式
            else:
                return False
        return True

    def dragEnterEvent(self, e) -> None:
        md = e.mimeData()
        if (
            md.hasUrls()
            or md.hasImage()
            or any(f.startswith("image/") for f in md.formats())
            or (md.hasText() and md.text().strip())
        ):
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        self.ingest(e.mimeData())
        e.acceptProposedAction()

    def _paste_clipboard(self) -> None:
        if not self.ingest(QApplication.clipboard().mimeData()):
            self.statusBar().showMessage("剪贴板为空", 4000)

    def _add_image(self, img: QImage) -> None:
        """位图拖拽（办公/聊天软件常见）：存为暂存目录里的 PNG 后按文件暂存。"""
        os.makedirs(STAGE_DIR, exist_ok=True)
        fd, path = tempfile.mkstemp(prefix="img_", suffix=".png", dir=STAGE_DIR)
        os.close(fd)
        if img.save(path, "PNG"):
            self.add_paths([path])
        else:
            os.remove(path)

    # ---- 退出清理 ----

    def closeEvent(self, e) -> None:
        """按设置删除 filetransfer_staged 下的临时文件；固定项引用的保留。"""
        if self.cfg["cleanup_on_exit"] and os.path.isdir(STAGE_DIR):
            keep = {
                os.path.normcase(p.value)
                for p in self.store.pinned_entries()
                if p.kind != "text"
            }
            for name in os.listdir(STAGE_DIR):
                path = os.path.join(STAGE_DIR, name)
                if os.path.isfile(path) and os.path.normcase(path) not in keep:
                    try:
                        os.remove(path)
                    except OSError:
                        pass  # 被其它程序占用：跳过
        super().closeEvent(e)

    # ---- 双击 ----

    def _open_item(self, item) -> None:
        e = item.data(Qt.ItemDataRole.UserRole)
        if e.kind == "text":
            new, ok = QInputDialog.getMultiLineText(self, "编辑文字", "内容:", e.value)
            if not ok:
                return
            if self.store.update_text(e, new):  # 编辑后为纯文本，换行保留
                if e.pinned:
                    save_pinned(self.store.pinned_entries())  # 固定文字内容变化同步 list.json
                self._refresh()
            else:
                self.statusBar().showMessage("与已有文字条目重复，未保存", 4000)
            return
        if os.path.exists(e.value):
            QDesktopServices.openUrl(QUrl.fromLocalFile(e.value))
        else:
            self.statusBar().showMessage("路径已不存在，请移除该条目", 4000)

    # ---- 设置 ----

    def _open_settings(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("设置")
        ck_top = QCheckBox("窗口置顶")
        ck_top.setChecked(self.cfg["always_on_top"])
        ck_snap = QCheckBox("贴边收起（拖到屏幕边缘吸附，鼠标离开自动收起）")
        ck_snap.setChecked(self.cfg["edge_snap"])
        ck_rm = QCheckBox("拖出到其它软件后从列表移除（固定项除外）")
        ck_rm.setChecked(self.cfg["remove_on_drag_out"])
        ck_exit = QCheckBox("退出时删除暂存目录中的临时文件（固定项除外）")
        ck_exit.setChecked(self.cfg["cleanup_on_exit"])
        ck_start_hidden = QCheckBox("启动时不显示主界面（从托盘进入）")
        ck_start_hidden.setChecked(self.cfg["start_hidden"])
        ck_min_tray = QCheckBox("最小化到托盘图标")
        ck_min_tray.setChecked(self.cfg["minimize_to_tray"])
        ck_copy = QCheckBox("自动复制到剪贴板（拖出后生效，文字带样式）")
        ck_copy.setChecked(self.cfg["auto_copy_on_drag"])
        sp_threshold = QSpinBox()
        sp_threshold.setRange(10, 200)
        sp_threshold.setValue(self.cfg["snap_threshold"])
        sp_delay = QDoubleSpinBox()
        sp_delay.setRange(0.3, 10.0)
        sp_delay.setSingleStep(0.5)
        sp_delay.setValue(self.cfg["hide_delay"])
        cb_mod = QComboBox()
        cb_mod.addItems(["Ctrl", "Alt", "Shift"])
        idx = (
            MODIFIER_KEYS.index(self.cfg["drag_modifier"])
            if self.cfg["drag_modifier"] in MODIFIER_KEYS
            else 0
        )
        cb_mod.setCurrentIndex(idx)
        cb_mode = QComboBox()
        cb_mode.addItems(["按住", "状态锁定"])
        modes = ["hold", "lock"]
        cb_mode.setCurrentIndex(
            modes.index(self.cfg["modifier_mode"])
            if self.cfg["modifier_mode"] in modes
            else 0
        )
        form = QFormLayout()
        form.addRow("贴边容差 (px)", sp_threshold)
        form.addRow("收起延迟 (秒)", sp_delay)
        form.addRow("触发修饰键", cb_mod)
        form.addRow("触发方式", cb_mode)
        btn_about = QPushButton("关于")
        btn_about_qt = QPushButton("关于QT")
        btn_about.clicked.connect(self._open_about)
        btn_about_qt.clicked.connect(self._open_about_qt)
        about_row = QHBoxLayout()
        about_row.addWidget(btn_about)
        about_row.addWidget(btn_about_qt)
        about_row.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay = QVBoxLayout(dlg)
        lay.addWidget(ck_top)
        lay.addWidget(ck_snap)
        lay.addWidget(ck_rm)
        lay.addWidget(ck_exit)
        lay.addWidget(ck_start_hidden)
        lay.addWidget(ck_min_tray)
        lay.addWidget(ck_copy)
        lay.addLayout(form)
        lay.addLayout(about_row)
        lay.addWidget(buttons)
        if dlg.exec():
            self.cfg.update(
                {
                    "always_on_top": ck_top.isChecked(),
                    "edge_snap": ck_snap.isChecked(),
                    "remove_on_drag_out": ck_rm.isChecked(),
                    "cleanup_on_exit": ck_exit.isChecked(),
                    "start_hidden": ck_start_hidden.isChecked(),
                    "minimize_to_tray": ck_min_tray.isChecked(),
                    "auto_copy_on_drag": ck_copy.isChecked(),
                    "snap_threshold": sp_threshold.value(),
                    "hide_delay": sp_delay.value(),
                    "drag_modifier": MODIFIER_KEYS[cb_mod.currentIndex()],
                    "modifier_mode": modes[cb_mode.currentIndex()],
                }
            )
            settings.save(self.cfg)
            self._apply_settings()

    def _apply_settings(self) -> None:
        self.setWindowFlag(
            Qt.WindowType.WindowStaysOnTopHint, self.cfg["always_on_top"]
        )
        self.show()  # 改窗口 flag 会隐藏窗口，需重新显示
        self.snap.set_enabled(self.cfg["edge_snap"])
        self.snap.THRESHOLD = self.cfg["snap_threshold"]
        self.snap.HIDE_DELAY = self.cfg["hide_delay"]
        self.listw.drag_modifier = self.cfg["drag_modifier"]
        self.listw.remove_after_drag = self.cfg["remove_on_drag_out"]
        self.listw.modifier_mode = self.cfg["modifier_mode"]
        if self.cfg["modifier_mode"] != "lock":
            self._mod_locked = False  # 回到按住模式时清除锁定状态
            self.listw.mod_locked = False
        self._mod_state.setVisible(self.cfg["modifier_mode"] == "lock")
        self._update_mod_state()

    # ---- 关于 / 关于Qt ----

    @staticmethod
    def _text_dialog(parent, title: str, html: str, size) -> QDialog:
        dlg = QDialog(parent)
        dlg.setWindowTitle(title)
        label = QLabel(html, dlg)
        label.setWordWrap(True)
        label.setOpenExternalLinks(True)
        # 必须同时允许链接可点，否则 TextSelectableByMouse 会把链接点掉
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(dlg.accept)
        lay = QVBoxLayout(dlg)
        lay.addWidget(label)
        lay.addWidget(buttons)
        dlg.resize(*size)
        return dlg

    def _about_dialog(self) -> QDialog:
        html = (
            "<h2>文件中转站</h2>"
            f"<p>版本 {__version__}</p>"
            "<p>功能：把文件、文件夹、文字拖入或 Ctrl+V 粘贴暂存；"
            "分类标签（全部/文件/文件夹/文字）管理；双击打开文件/文件夹、编辑文字；"
            "从列表拖出到其它软件（按住修饰键可带样式）；"
            "支持贴边收起、右键固定与调整顺序。</p>"
            "<p>作者：HAF半个水果</p>"
            '<p>图标：<a href="https://www.flaticon.com/free-icon/file-transfer_5442202" '
            'title="file transfer icons">File transfer icons created by Ajmal Naha - Flaticon</a></p>'
            "<p>许可：AGPL-3.0（GNU Affero General Public License v3.0）<br>"
            '<a href="https://www.gnu.org/licenses/agpl-3.0.html">'
            "https://www.gnu.org/licenses/agpl-3.0.html</a></p>"
        )
        return self._text_dialog(self, "关于 文件中转站", html, (440, 320))

    def _open_about(self) -> None:
        self._about_dialog().exec()

    def _about_qt_dialog(self) -> QDialog:
        html = (
            "<h2>关于 Qt</h2>"
            f"<p>本软件通过 PyQt6 {PYQT_VERSION_STR} 使用 Qt {QT_VERSION_STR}。</p>"
            "<p>Qt 许可：GPL-3.0（GNU General Public License v3）。</p>"
            "<p>PyQt6 许可：GPL v3（Riverbank Computing）。</p>"
            "<p>Qt 是 The Qt Company Ltd. 的商标。</p>"
            "<p>许可详情：<br>"
            '<a href="https://www.qt.io/licensing">https://www.qt.io/licensing</a><br>'
            '<a href="https://www.riverbankcomputing.com/software/pyqt/">'
            "https://www.riverbankcomputing.com/software/pyqt/</a></p>"
        )
        return self._text_dialog(self, "关于 Qt", html, (460, 360))

    def _open_about_qt(self) -> None:
        self._about_qt_dialog().exec()

    # ---- 刷新 ----

    def _refresh(self) -> None:
        kind = KINDS[self.tabs.currentIndex()]
        entries = self.store.entries(kind)
        self.listw.set_entries(entries)
        total = len(self.store)
        if kind is None:
            self._count.setText(f"已暂存 {total} 项")
        else:
            self._count.setText(f"本类 {len(entries)} 项，共 {total} 项")
