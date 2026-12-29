"""Start the G17 server (for the extension) and the Streamlit app together.

    python run_g17.py                        # Ctrl+C stops both
    python run_g17.py --streamlit-port 8502  # the popup's link still opens 8501
"""

import argparse
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def in_use(port):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def stop_on_signal(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description="G17 server + Streamlit app")
    parser.add_argument("--streamlit-port", type=int, default=8501)
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # old Windows consoles

    from g17 import score, server

    try:
        httpd = server.make_server()
    except OSError:
        sys.exit(f"Port {server.PORT} is busy. Is run_g17.py already running?")
    threading.Thread(target=score.warm_up, daemon=True).start()
    signal.signal(signal.SIGINT, stop_on_signal)  # also when started from a script
    signal.signal(signal.SIGTERM, stop_on_signal)

    app = None
    if in_use(args.streamlit_port):
        print(f"Port {args.streamlit_port} is already in use: not starting a second Streamlit app.")
    else:
        app = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", "app.py",
             "--server.address", "127.0.0.1", "--server.port", str(args.streamlit_port),
             "--server.headless", "true", "--browser.gatherUsageStats", "false"],
            cwd=ROOT)
    print(f"G17 server: http://{server.HOST}:{server.PORT}")
    print(f"Streamlit app: http://127.0.0.1:{args.streamlit_port}")
    print("Ctrl+C to stop.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        if app and app.poll() is None:
            app.terminate()
            try:
                app.wait(timeout=10)
            except subprocess.TimeoutExpired:
                app.kill()
        print("Stopped.")


if __name__ == "__main__":
    main()
