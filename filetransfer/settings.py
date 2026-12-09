"""设置读写带默认值兜底。"""
import json
import os
import sys

if getattr(sys, "frozen", False):  # PyInstaller 单文件：数据放 exe 旁，不能用 __file__
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    # 包的上一级目录 = run.bat / venv 所在的启动目录
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_PATH = os.path.join(BASE_DIR, "settings.json")

ICON_NAME = "file-transfer_256x256.ico"


def icon_path() -> str:
    """图标路径：开发时在包内 ico/；打包后在 _MEIPASS 资源目录。"""
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, "filetransfer", "ico", ICON_NAME)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "ico", ICON_NAME)

DEFAULTS = {
    "always_on_top": True,
    "edge_snap": True,
    "snap_threshold": 60,
    "hide_delay": 1.5,
    "drag_modifier": "shift",
    "modifier_mode": "hold",
    "remove_on_drag_out": False,
    "auto_copy_on_drag": True,
    "cleanup_on_exit": True,
    "start_hidden": False,
    "minimize_to_tray": False,
}


def load(path: str = SETTINGS_PATH) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return dict(DEFAULTS)
    return {**DEFAULTS, **{k: data[k] for k in DEFAULTS if k in data}}


def save(data: dict, path: str = SETTINGS_PATH) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump({k: data.get(k, DEFAULTS[k]) for k in DEFAULTS}, f, ensure_ascii=False, indent=2)
