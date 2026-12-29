"""Run optional Node UI-controller contract check with actual manager HTTP API.
This does not use a browser layout engine; see check_manager_browser.py for that."""
import subprocess
import tempfile
import threading
from pathlib import Path
from manager.server import make_server

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        server = make_server(0, data_dir=temp)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            subprocess.run(["node", str(Path(__file__).with_name("test_manager_ui.js")),
                            f"http://127.0.0.1:{server.server_port}"], check=True)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
