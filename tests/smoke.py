"""离屏冒烟自检：在项目根目录运行 `python -m tests.smoke`。

只读写临时目录与自检专用文件，绝不触碰用户真实的 list.json / settings.json。
"""
import os
import sys
import tempfile


def smoke() -> None:
    """验证添加/分类/去重/文本编辑/移除/清空/MIME/固定/托盘/打包路径等。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    # 隔离 list.json：自检绝不读取或改写用户真实的固定清单
    from filetransfer import storage as storage_mod

    _pin_dir = tempfile.mkdtemp(prefix="filetransfer_smoke_")
    storage_mod.LIST_PATH = os.path.join(_pin_dir, "list.json")
    assert storage_mod.LIST_PATH.startswith(tempfile.gettempdir())
    from PyQt6.QtCore import (
        QBuffer,
        QIODevice,
        QMimeData,
        QPoint,
        QPointF,
        QT_VERSION_STR,
        Qt,
        QUrl,
    )
    from PyQt6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QImage
    from PyQt6.QtWidgets import QApplication, QLabel

    from filetransfer import __version__
    from filetransfer import window as window_mod
    from filetransfer.filelist import MODIFIER_FLAGS, entry_label, mime_for, text_mime
    from filetransfer.settings import BASE_DIR, DEFAULTS, load as load_settings, save as save_settings
    from filetransfer.storage import STAGE_DIR, load_pinned, save_pinned
    from filetransfer.window import ToolWindow, _image_of

    app = QApplication(sys.argv[:1])
    win = ToolWindow()

    def _drop(md) -> None:
        ev = QDropEvent(
            QPointF(0, 0),
            Qt.DropAction.CopyAction,
            md,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.dropEvent(ev)
        assert ev.isAccepted()

    def _png_bytes(img) -> bytes:
        b = QBuffer()
        b.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(b, "PNG")
        out = bytes(b.data())
        b.close()
        return out

    assert win.tabs.count() == 4
    assert win.snap.edge is None  # 未贴边

    # 贴边几何换算（回归：staticmethod 漏用 self 曾在此报 NameError）
    scr = win.screen().availableGeometry()
    frm = win.frameGeometry()
    for edge in ("left", "right", "top", "bottom"):
        assert isinstance(win.snap._shown_topleft(frm, scr, edge), QPoint)
        assert isinstance(win.snap._hidden_topleft(frm, scr, edge), QPoint)

    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "a.txt")
        with open(f, "w") as fh:
            fh.write("x")
        sub = os.path.join(d, "sub")
        os.makedirs(sub)

        win.add_paths([f, f, sub])
        assert len(win.store) == 2, win.store.entries()
        win.add_text("hello\nworld")
        win.add_text("hello\nworld")  # 相同文字去重
        assert len(win.store) == 3, win.store.entries()
        assert win._count.text() == "已暂存 3 项"
        assert win.listw.count() == 3  # 全部标签

        # 分类标签过滤
        assert len(win.store.entries("file")) == 1
        assert len(win.store.entries("dir")) == 1
        assert len(win.store.entries("text")) == 1
        win.tabs.setCurrentIndex(2)  # 文件夹
        assert win.listw.count() == 1 and win._count.text() == "本类 1 项，共 3 项"
        win.tabs.setCurrentIndex(0)

        # 拖出 MIME：文件 → urls，文字 → text
        mime = mime_for(win.store.entries())
        assert mime.hasUrls() and mime.hasText()
        assert mime.text() == "hello\nworld"

        # 按住修饰键拖出：文件/文件夹按路径文本给出（不再给 uri 列表）
        fe = win.store.entries("file")[0]
        mod_mime = mime_for([fe], styled=True)
        assert not mod_mime.hasUrls() and mod_mime.text() == fe.value

        # 文本编辑与重复检测
        texts = win.store.entries("text")
        assert win.store.update_text(texts[0], "changed") is True
        win.add_text("dup")
        texts = win.store.entries("text")
        assert win.store.update_text(texts[1], "changed") is False  # 与已有重复
        assert len(win.store.entries("text")) == 2

        # 移除 / 清空（此时尚有 dir、changed、dup 共 3 条）
        win.listw.setCurrentRow(0)
        win.remove_selected()
        assert len(win.store) == 3, win.store.entries()
        win.clear_all()
        assert len(win.store) == 0
        assert win._count.text() == "已暂存 0 项"

        # 拖入格式：浏览器链接 → 文字
        md = QMimeData()
        md.setUrls([QUrl("https://example.com/a.png")])
        _drop(md)
        assert [e.value for e in win.store.entries("text")] == [
            "https://example.com/a.png"
        ]

        # 纯位图（聊天/办公软件常见）→ 存为临时 PNG 文件
        img = QImage(2, 2, QImage.Format.Format_RGB32)
        img.fill(0)
        md = QMimeData()
        md.setData("application/x-qt-image", _png_bytes(img))
        _drop(md)
        files = win.store.entries("file")
        assert len(files) == 1 and os.path.exists(files[0].value)

        # 办公软件式位图：只提供 image/png（无 application/x-qt-image）
        md_png = QMimeData()
        md_png.setData("image/png", _png_bytes(img))
        _drop(md_png)
        assert len(win.store.entries("file")) == 2

        # 图片格式竞争：像素多的胜出（原图通常更大）
        big = QImage(8, 8, QImage.Format.Format_RGB32)
        big.fill(0xFF0000FF)
        small = QImage(2, 2, QImage.Format.Format_RGB32)
        small.fill(0xFF00FF00)
        md_cmp = QMimeData()
        md_cmp.setData("image/png", _png_bytes(big))
        md_cmp.setData("application/x-qt-image", _png_bytes(small))
        picked = _image_of(md_cmp)
        assert picked is not None and picked.width() == 8

        # 同尺寸时无损 PNG 优先于 JPEG 等有损格式
        red = QImage(2, 2, QImage.Format.Format_RGB32)
        red.fill(0xFFFF0000)
        green = QImage(2, 2, QImage.Format.Format_RGB32)
        green.fill(0xFF00FF00)
        md_tie = QMimeData()
        md_tie.setData("image/png", _png_bytes(red))
        md_tie.setData("image/jpeg", _png_bytes(green))
        picked = _image_of(md_tie)
        assert picked is not None and picked.pixelColor(0, 0).red() == 255

        # 纯文本路径 → 文件条目（f 在临时目录已保全，按文件名匹配）
        md = QMimeData()
        md.setText(f)
        _drop(md)
        file_vals = [e.value for e in win.store.entries("file")]
        assert any(v.endswith("a.txt") for v in file_vals)

        # 普通文字 → 文字条目
        md = QMimeData()
        md.setText("hello world")
        _drop(md)
        assert "hello world" in [e.value for e in win.store.entries("text")]

        # 拖入接受性：普通文字、只有 image/png 的位图（办公软件）
        for probe in (md, md_png):
            enter = QDragEnterEvent(
                QPointF(0, 0),
                Qt.DropAction.CopyAction,
                probe,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            enter.ignore()
            win.dragEnterEvent(enter)
            assert enter.isAccepted()

        # 临时目录源文件在拖入时已保全：源被清理后条目仍可用
        staged_f = next(
            v for v in (e.value for e in win.store.entries("file")) if v.endswith("a.txt")
        )
        assert os.path.dirname(staged_f) == STAGE_DIR
        assert os.path.dirname(STAGE_DIR) == BASE_DIR  # staged 在启动脚本同目录
        assert os.path.exists(os.path.join(BASE_DIR, "run.bat"))
        assert os.path.isdir(STAGE_DIR)  # 按需自动创建
        os.remove(f)  # 模拟浏览器清理临时文件
        assert os.path.exists(staged_f)

        # 文字添加保留样式；编辑后样式丢失但换行保留（不变成一行）
        md_html = QMimeData()
        md_html.setText("line1\nline2")
        md_html.setHtml("<b>line1</b><br>line2")
        _drop(md_html)
        te = win.store.entries("text")[-1]
        assert te.value == "line1\nline2" and te.html == "<b>line1</b><br>line2"
        styled = text_mime([te], styled=True)
        assert styled.text() == "line1\nline2" and styled.html() == te.html
        assert not text_mime([te], styled=False).hasHtml()
        assert win.store.update_text(te, "edited1\nedited2")
        te = win.store.entries("text")[-1]
        assert te.value == "edited1\nedited2" and te.html == "" and "\n" in te.value

        # 带样式复制末尾不带回车/尾部 <br>（粘贴到其它软件不多一行）
        win.add_text("tail\n", "<b>x</b><br>")
        tail = win.store.entries("text")[-1]
        tm = text_mime([tail], True)
        assert tm.html() == "<b>x</b>" and tm.text() == "tail"

        # 失效路径 → 降级为文字条目，不再提示“不存在”
        gone = os.path.join(d, "gone.bin")
        win.add_paths([gone])
        assert win.store.entries("text")[-1].value == os.path.normpath(
            os.path.abspath(gone)
        )

        # 右键“复制” → 剪贴板得到文件 URL
        win.listw.setCurrentRow(1)  # 一个文件条目
        win.listw._copy()
        assert QApplication.clipboard().mimeData().hasUrls()

        # 右键“复制路径为文本” → 剪贴板为该文件的绝对路径文本
        expected_path = win.listw.selected_entries()[0].value
        win.listw._copy_path_text()
        assert QApplication.clipboard().text() == expected_path

        # 设置文件：读写在指定路径，缺失回退默认值（不触碰真实 settings.json）
        sp = os.path.join(d, "settings_test.json")
        save_settings({**DEFAULTS, "snap_threshold": 123}, sp)
        assert load_settings(sp)["snap_threshold"] == 123
        assert load_settings(os.path.join(d, "missing.json")) == DEFAULTS
        assert DEFAULTS["drag_modifier"] in MODIFIER_FLAGS

        # 设置生效：置顶开关可切换
        win.cfg["always_on_top"] = False
        win._apply_settings()
        assert not (win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        win.cfg["always_on_top"] = True
        win._apply_settings()
        assert win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint

        # 裸文件名（在其它软件里复制的名称）→ 按文字暂存，绝不按相对路径解析
        # 回归：cwd 下恰有同名文件且已在列表时，曾被当成路径、又因重复被跳过
        bare = "smoke_bare_name.txt"
        bare_path = os.path.join(os.getcwd(), bare)
        with open(bare_path, "w") as fh:
            fh.write("x")
        win.add_paths([bare_path])  # 文件本身先入列，制造“重复”条件
        md_name = QMimeData()
        md_name.setText(bare)
        _drop(md_name)
        assert any(
            e.kind == "text" and e.value == bare for e in win.store.entries()
        ), "裸文件名应作为文字条目加入"
        win.store.remove(
            [e for e in win.store.entries() if str(e.value).endswith(bare)]
        )
        os.remove(bare_path)

        # 调整顺序：倒序重排
        before = [e.value for e in win.store.entries()]
        win.store.set_order(list(reversed(win.store.entries())))
        assert [e.value for e in win.store.entries()] == before[::-1]

        # 清理自检产生的暂存文件
        for e in win.store.entries("file"):
            if os.path.exists(e.value):
                os.remove(e.value)

        # 固定：标记、清空保留、list.json 往返（用临时路径，不写真实文件）
        target = win.store.entries("file")[0]
        assert win.store.set_pinned([target], True) == 1
        pinned = win.store.pinned_entries()
        assert len(pinned) == 1 and entry_label(pinned[0]).startswith("[已固定] ")
        win.clear_all()
        assert len(win.store) == 1 and win.store.pinned_entries() == pinned
        lp = os.path.join(d, "list_test.json")
        save_pinned(pinned, lp)
        back = load_pinned(lp)
        assert len(back) == 1 and back[0].value == pinned[0].value and back[0].pinned

    # 关于 / 关于Qt：内容完整，版本取自全局 __version__，链接可点击
    assert win.windowTitle() == "文件中转站"
    about_label = win._about_dialog().findChild(QLabel)
    about = about_label.text()
    assert "文件中转站" in about and "HAF半个水果" in about and "AGPL" in about
    assert "Flaticon" in about and "file-transfer_5442202" in about
    assert __version__ in about and "功能" in about
    assert about_label.openExternalLinks()
    assert about_label.textInteractionFlags() & Qt.TextInteractionFlag.LinksAccessibleByMouse
    about_qt_label = win._about_qt_dialog().findChild(QLabel)
    about_qt = about_qt_label.text()
    assert "GPL-3.0" in about_qt and "PyQt6" in about_qt and QT_VERSION_STR in about_qt
    assert about_qt_label.textInteractionFlags() & Qt.TextInteractionFlag.LinksAccessibleByMouse

    # 拖出后移除（默认关闭）：开启后只移除非固定项
    assert DEFAULTS["remove_on_drag_out"] is False  # 默认关闭
    win.cfg["remove_on_drag_out"] = False
    win.add_text("victim")
    victim = win.store.entries("text")[0]
    pinned_e = win.store.pinned_entries()[0]
    win._on_dragged_out([victim, pinned_e])
    assert len(win.store) == 2  # 关闭时不移除
    win.cfg["remove_on_drag_out"] = True
    win._on_dragged_out([victim, pinned_e])
    assert len(win.store) == 1 and win.store.pinned_entries()  # 固定项保留

    # 拖回本窗口 / 原地小距离拖动不算拖出：落点在窗口内不移除
    win.listw.remove_after_drag = True
    outside = win.frameGeometry().topLeft() - QPoint(999, 999)
    inside = win.frameGeometry().center()
    assert win.listw._should_remove_after_drag(Qt.DropAction.CopyAction, outside) is True
    assert win.listw._should_remove_after_drag(Qt.DropAction.CopyAction, inside) is False
    assert win.listw._should_remove_after_drag(Qt.DropAction.IgnoreAction, outside) is False
    win.listw.remove_after_drag = False
    assert win.listw._should_remove_after_drag(Qt.DropAction.CopyAction, outside) is False

    # 文件/文件夹不存在 → 列表红色字体
    # 用 STAGE_DIR 内的文件：它不会被“临时目录保全”逻辑再复制，任何位置运行都成立
    os.makedirs(STAGE_DIR, exist_ok=True)
    dead = os.path.join(STAGE_DIR, "smoke_red.txt")
    with open(dead, "w") as fh:
        fh.write("x")
    win.add_paths([dead])
    os.remove(dead)
    win._refresh()
    rows = [
        i
        for i in range(win.listw.count())
        if str(win.listw.item(i).data(Qt.ItemDataRole.UserRole).value).endswith(
            "smoke_red.txt"
        )
    ]
    assert rows and win.listw.item(rows[0]).foreground().color().red() > 100

    # 退出清理（默认开启）：删 staged 下未被固定项引用的临时文件
    assert DEFAULTS["cleanup_on_exit"] is True
    os.makedirs(STAGE_DIR, exist_ok=True)
    keep_path = os.path.join(STAGE_DIR, "smoke_keep.txt")
    junk_path = os.path.join(STAGE_DIR, "smoke_junk.txt")
    for p in (keep_path, junk_path):
        with open(p, "w") as fh:
            fh.write("x")
    win.store.remove(win.store.entries())  # 重新构造场景
    win.add_paths([keep_path])
    win.store.set_pinned(win.store.entries(), True)
    win.cfg["cleanup_on_exit"] = True
    win.closeEvent(QCloseEvent())
    assert os.path.exists(keep_path) and not os.path.exists(junk_path)
    win.store.remove(win.store.entries())
    os.remove(keep_path)

    # 图标 / 托盘 / 新设置默认值
    assert not win.windowIcon().isNull()
    assert win.tray.isVisible()
    tray_texts = [a.text() for a in win._tray_menu.actions() if not a.isSeparator()]
    assert tray_texts == ["显示主界面", "设置", "退出"]
    assert DEFAULTS["start_hidden"] is False and DEFAULTS["minimize_to_tray"] is False

    # 最小化到托盘：开启后最小化即隐藏主界面
    win.cfg["minimize_to_tray"] = True
    win.show()
    win.setWindowState(win.windowState() | Qt.WindowState.WindowMinimized)
    QApplication.processEvents()
    assert not win.isVisible()

    # 移除选中：固定项可移除，且同步写 list.json（回归：曾只删内存、重启后“复活”）
    win.add_text("pinned to remove")
    pe = win.store.entries("text")[0]
    win.store.set_pinned([pe], True)
    saved = []
    orig_save = window_mod.save_pinned
    window_mod.save_pinned = lambda entries=None, path=None: saved.append(
        [e.value for e in entries]
    )
    try:
        win.listw.setCurrentRow(0)
        win.remove_selected()
    finally:
        window_mod.save_pinned = orig_save
    assert len(win.store) == 0 and saved == [[]]

    # 编辑固定文字：固定标记保留（回归：曾被静默取消固定）
    win.add_text("keep pin")
    te = win.store.entries("text")[0]
    win.store.set_pinned([te], True)
    te = win.store.entries("text")[0]
    assert win.store.update_text(te, "edited text") is True
    edited = win.store.entries("text")[0]
    assert edited.pinned and edited.value == "edited text"
    win.store.remove(win.store.entries())

    # 修饰键触发方式：按住=实时读键；状态锁定=按一次切换（效果等同真实按住）
    from PyQt6.QtCore import QEvent
    from PyQt6.QtGui import QKeyEvent

    assert DEFAULTS["modifier_mode"] == "hold"
    assert win.listw._styled_drag() is False  # 按住模式、无按键
    win.cfg["modifier_mode"] = "lock"
    win._apply_settings()
    assert not win._mod_state.isHidden()  # 仅状态锁定模式显示
    assert win._mod_state.text() == "状态锁定：未按"
    assert win.listw._styled_drag() is False  # 未锁定 → 等同未按住
    press = QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier
    )
    win.keyPressEvent(press)
    assert win._mod_locked and win.listw._styled_drag() is True
    assert win._mod_state.text() == "状态锁定：按住"
    win.keyPressEvent(press)  # 再按一次 → 未按
    assert not win._mod_locked and win.listw._styled_drag() is False
    assert win._mod_state.text() == "状态锁定：未按"
    win.cfg["modifier_mode"] = "hold"
    win._apply_settings()
    assert win._mod_state.isHidden()  # 按住模式不显示，且锁定状态被清除
    assert not win.listw.mod_locked

    # 拖出后自动复制（默认开）：文件→URL 同右键“复制”，文字带 HTML；关闭时不复制
    assert DEFAULTS["auto_copy_on_drag"] is True
    os.makedirs(STAGE_DIR, exist_ok=True)
    auto_f = os.path.join(STAGE_DIR, "smoke_auto.txt")
    with open(auto_f, "w") as fh:
        fh.write("x")
    win.add_paths([auto_f])  # STAGE_DIR 内不再保全，路径原样入列
    win.add_text("styled copy", "<b>bold</b>")
    both = win.store.entries()
    win.cfg["auto_copy_on_drag"] = True
    win._on_drag_copied(both)
    clip = QApplication.clipboard().mimeData()
    assert clip.hasUrls() and clip.hasText() and clip.hasHtml()
    assert "<b>bold</b>" in clip.html()
    win.cfg["auto_copy_on_drag"] = False
    QApplication.clipboard().setText("sentinel")
    win._on_drag_copied(both)
    assert QApplication.clipboard().text() == "sentinel"  # 关闭时不动剪贴板
    win.store.remove(win.store.entries())
    os.remove(auto_f)

    # Ctrl+C 复制快捷键：复制条目原文，不带 [已固定]/[文字] 显示标签
    os.makedirs(STAGE_DIR, exist_ok=True)
    c_f = os.path.join(STAGE_DIR, "smoke_copy.txt")
    with open(c_f, "w") as fh:
        fh.write("x")
    win.add_paths([c_f])
    win.add_text("original text\nsecond line")
    win.store.set_pinned(win.store.entries(), True)  # 全部固定 → 标签含“已固定”
    win._refresh()  # set_pinned 是模型层操作，需刷新列表重绘标签
    labels = [win.listw.item(i).text() for i in range(win.listw.count())]
    assert labels[0].startswith("[已固定] ")
    assert labels[1].startswith("[已固定，文字] ")  # 多标签合并为一个方括号
    win.listw.setCurrentRow(1)  # 文字条目
    press = QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier
    )
    win.listw.keyPressEvent(press)
    clip_text = QApplication.clipboard().text()
    assert clip_text == "original text\nsecond line"
    assert "[已固定" not in clip_text and "[文字]" not in clip_text
    win.store.remove(win.store.entries())
    os.remove(c_f)

    # 退出：隐藏状态（最小化到托盘/启动不显示）下关闭窗口不会触发
    # lastWindowClosed，事件循环不退出会残留后台进程，必须显式 quit
    win._quit()
    assert not win.isVisible()

    # 清理隔离的 list.json 临时目录
    try:
        os.remove(storage_mod.LIST_PATH)
        os.rmdir(_pin_dir)
    except OSError:
        pass

    print("SMOKE OK")


if __name__ == "__main__":
    smoke()
