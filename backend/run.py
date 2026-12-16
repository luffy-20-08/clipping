import sys
from pathlib import Path

CURRENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = CURRENT_DIR.parent
for p in (str(CURRENT_DIR), str(ROOT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import uvicorn
from core.config import HOST, PORT

import os

if __name__ == "__main__":
    # Auto-reload restarts the server whenever a backend file changes, which kills running jobs
    # (including hours-long live sessions). Off for normal use; set AUTOSHORTS_DEV_RELOAD=1 while
    # developing the backend.
    reload = os.getenv("AUTOSHORTS_DEV_RELOAD", "0") == "1"
    print(f"Starting AutoShorts API server on http://{HOST}:{PORT} (auto-reload {'on' if reload else 'off'})")
    uvicorn.run("main:app", host=HOST, port=PORT, reload=reload)
