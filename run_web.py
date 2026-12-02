"""启动可视化看板：python run_web.py，然后打开 http://127.0.0.1:5000"""
import sys

import uvicorn

from webapp.app import app

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")