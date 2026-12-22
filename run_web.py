"""启动可视化看板。

默认只听 127.0.0.1（本机）。要给局域网内其他人访问，设 SYNCGUARD_HOST=0.0.0.0。
启动时会建管理员（首次）并打印本机 IP，方便把地址发给同事。
"""
import os
import socket
import sys

import uvicorn

from syncguard import auth
from webapp.app import app


def _start_scheduler():
    """run_web.py 启动时开一个后台线程跑调度（SYNCGUARD_SCHEDULER=0 可关）。"""
    if os.environ.get("SYNCGUARD_SCHEDULER", "1") == "0":
        return
    import threading
    from syncguard import scheduler as sch
    jobs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs")
    threading.Thread(target=sch.loop, args=(jobs_dir,), daemon=True).start()


def _lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    host = os.environ.get("SYNCGUARD_HOST", "127.0.0.1")

    pwd = auth.ensure_bootstrap()
    if pwd:
        print("=" * 60)
        print("首次启动：已创建管理员 admin")
        print(f"    初始密码：{pwd}")
        print("请登录后立刻改掉：python -m syncguard user passwd --name admin")
        print("=" * 60)

    spa_index = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "webapp", "static", "app", "index.html")
    if not os.path.exists(spa_index):
        print("[提示] 前端尚未构建：新版界面 /app 会显示提示页。运行 scripts\build_web.ps1")

    print(f"监听 {host}:{port}；本机访问 http://127.0.0.1:{port}")
    if host == "0.0.0.0":
        print(f"局域网访问 http://{_lan_ip()}:{port}（需要放行防火墙）")
    _start_scheduler()
    uvicorn.run(app, host=host, port=port, log_level="info")
