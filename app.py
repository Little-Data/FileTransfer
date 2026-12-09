"""打包入口（PyInstaller 用）：与 python -m filetransfer 等价。"""
import sys

from filetransfer.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
