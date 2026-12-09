"""暂存区数据模型：文件、文件夹、文字三类条目"""
import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass

from .settings import BASE_DIR

KIND_FILE = "file"
KIND_DIR = "dir"
KIND_TEXT = "text"

# 暂存保全目录：与启动脚本同目录，按需创建
STAGE_DIR = os.path.join(BASE_DIR, "filetransfer_staged")
# 固定条目清单：与启动脚本同目录
LIST_PATH = os.path.join(BASE_DIR, "list.json")


@dataclass(frozen=True)
class Entry:
    kind: str  # "file" | "dir" | "text"
    value: str  # 路径或文本内容
    html: str = ""  # 文字条目的原始样式（编辑后丢失）
    pinned: bool = False  # 固定项：清空时保留，顺序随 list.json 保存


def _key(e: Entry) -> str:
    if e.kind == KIND_TEXT:
        return "text:" + e.value
    return os.path.normcase(e.value)  # Windows 路径不区分大小写


def _under(p: str, root: str) -> bool:
    p = os.path.normcase(os.path.abspath(p))
    root = os.path.normcase(os.path.abspath(root))
    return p == root or p.startswith(root + os.sep)


def _preserve(p: str) -> str:
    """临时目录的源文件（浏览器/办公软件拖入）常在拖拽后被清理，先落盘保全。"""
    os.makedirs(STAGE_DIR, exist_ok=True)
    digest = hashlib.sha256(os.path.normcase(p).encode()).hexdigest()[:8]
    dst = os.path.join(STAGE_DIR, digest + "_" + os.path.basename(p))
    if not os.path.exists(dst):
        try:
            os.link(p, dst)  # 硬链接：零拷贝，源被删除后内容仍在
        except OSError:
            shutil.copy2(p, dst)
    return dst


def load_pinned(path: str | None = None) -> list[Entry]:
    """读取固定条目清单；文件缺失/损坏时返回空表。path 缺省时调用时取 LIST_PATH。"""
    path = LIST_PATH if path is None else path
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for it in data if isinstance(data, list) else []:
        if isinstance(it, dict) and it.get("kind") in (KIND_FILE, KIND_DIR, KIND_TEXT) and "value" in it:
            out.append(Entry(it["kind"], it["value"], str(it.get("html", "")), True))
    return out


def save_pinned(entries, path: str | None = None) -> None:
    """按当前顺序保存固定条目（顺序也会被保存）。path 缺省时调用时取 LIST_PATH。"""
    path = LIST_PATH if path is None else path
    with open(path, "w", encoding="utf-8") as f:
        json.dump(
            [{"kind": e.kind, "value": e.value, "html": e.html} for e in entries],
            f,
            ensure_ascii=False,
            indent=2,
        )


class StagedStore:
    def __init__(self) -> None:
        self._entries: list[Entry] = []
        self._seen: set[str] = set()

    def restore(self, entries) -> None:
        """启动时恢复固定条目：不校验存在性，原样保留。"""
        for e in entries:
            if _key(e) not in self._seen:
                self._seen.add(_key(e))
                self._entries.append(e)

    def add_paths(self, paths) -> list[Entry]:
        """添加路径：临时目录中的文件先保全；不存在的降级为文字条目（不提示“不存在”）。"""
        added = []
        for p in paths:
            if not p:
                continue
            p = os.path.normpath(os.path.abspath(p))
            if not os.path.exists(p):
                e = Entry(KIND_TEXT, p)
            else:
                if (
                    os.path.isfile(p)
                    and _under(p, tempfile.gettempdir())
                    and not _under(p, STAGE_DIR)
                ):
                    p = _preserve(p)
                e = Entry(KIND_DIR if os.path.isdir(p) else KIND_FILE, p)
            if _key(e) not in self._seen:
                self._seen.add(_key(e))
                self._entries.append(e)
                added.append(e)
        return added

    def add_text(self, text: str, html: str = "") -> list[Entry]:
        """添加文字条目（保留原始样式 html；内容完全相同的只保留一条）。"""
        e = Entry(KIND_TEXT, text, html)
        if _key(e) in self._seen:
            return []
        self._seen.add(_key(e))
        self._entries.append(e)
        return [e]

    def set_pinned(self, entries, pinned: bool) -> int:
        """固定/取消固定指定条目，返回实际变化数量。"""
        keys = {_key(e) for e in entries}
        changed = 0
        out = []
        for e in self._entries:
            if _key(e) in keys and e.pinned != pinned:
                e = Entry(e.kind, e.value, e.html, pinned)
                changed += 1
            out.append(e)
        self._entries = out
        return changed

    def pinned_entries(self) -> list[Entry]:
        return [e for e in self._entries if e.pinned]

    def set_order(self, ordered) -> None:
        """按给定顺序重排全部条目；遗漏的项补到末尾。"""
        by_key = {_key(e): e for e in self._entries}
        used: set[str] = set()
        new = []
        for e in ordered:
            k = _key(e)
            if k in by_key and k not in used:
                used.add(k)
                new.append(by_key[k])
        new += [e for e in self._entries if _key(e) not in used]
        self._entries = new

    def remove(self, entries) -> int:
        """删除指定条目，返回删除数量。"""
        keys = {_key(e) for e in entries}
        before = len(self._entries)
        self._entries = [e for e in self._entries if _key(e) not in keys]
        self._seen -= keys
        return before - len(self._entries)

    def update_text(self, old: Entry, new: str) -> bool:
        """编辑文字条目：新内容为纯文本（样式丢失、换行保留）；与已有条目重复时返回 False。"""
        old_key, new_key = _key(old), _key(Entry(KIND_TEXT, new))
        if new_key == old_key:
            return True
        if new_key in self._seen:
            return False
        self._entries = [
            Entry(KIND_TEXT, new, "", e.pinned) if _key(e) == old_key else e
            for e in self._entries
        ]
        self._seen.discard(old_key)
        self._seen.add(new_key)
        return True

    def clear(self) -> None:
        """清空未固定的条目；固定项保留。"""
        self._entries = [e for e in self._entries if e.pinned]
        self._seen = {_key(e) for e in self._entries}

    def entries(self, kind: str | None = None) -> list[Entry]:
        """全部条目，或按类型过滤。"""
        if kind is None:
            return list(self._entries)
        return [e for e in self._entries if e.kind == kind]

    def __len__(self) -> int:
        return len(self._entries)
