"""PyCharm 入口。

等价于命令行 `python -m syncguard <参数>`。
在 PyCharm 里右键本文件 -> Modify Run Configuration，把参数填到 Parameters 里即可。
"""
import sys

from syncguard.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))