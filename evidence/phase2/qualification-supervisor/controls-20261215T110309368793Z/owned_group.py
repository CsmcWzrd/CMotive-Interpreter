import json
from pathlib import Path
import subprocess
import sys
import time
tracked = Path(sys.argv[1])
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
tracked.write_text(json.dumps({"status": "RUNNING", "child": child.pid}))
print("READY", flush=True)
try:
    child.wait()
except KeyboardInterrupt:
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    tracked.write_text(json.dumps({"status": "INTERRUPTED", "child_reaped": True}))
    sys.exit(130)
