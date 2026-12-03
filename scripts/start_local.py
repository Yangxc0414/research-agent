"""Start the local research runtime and Vite workbench with one command."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from prepare_local_demo import prepare_demo


def _wait_for(url, process, timeout=45):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError("process exited before %s became ready" % url)
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.25)
    raise RuntimeError("timed out waiting for %s" % url)


def _stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description="start the local research workbench")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--backend-port", type=int, default=8787)
    parser.add_argument("--frontend-port", type=int, default=5173)
    parser.add_argument("--project", default="")
    parser.add_argument("--skip-demo", action="store_true")
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()

    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise SystemExit("Node.js/npm was not found. Install Node.js 20+ and retry.")
    if not (ROOT / "apps" / "web" / "node_modules").is_dir():
        raise SystemExit("Frontend dependencies are missing. Run: cd apps/web && npm install")

    demo = None
    if not args.skip_demo:
        demo = prepare_demo(args.project or None)

    env = dict(os.environ)
    env["RESEARCH_AGENT_MODE"] = "test"
    env["RESEARCH_AGENT_API_ROOT"] = str(ROOT)
    env["RUNTIME_PROXY_URL"] = "http://%s:%d" % (args.host, args.backend_port)
    env["PYTHONIOENCODING"] = "utf-8"

    backend = subprocess.Popen(
        [sys.executable, "-m", "research_agent.runtime", "--host", args.host,
         "--port", str(args.backend_port)],
        cwd=str(ROOT), env=env,
    )
    frontend = None
    try:
        backend_url = "http://%s:%d" % (args.host, args.backend_port)
        frontend_url = "http://%s:%d" % (args.host, args.frontend_port)
        _wait_for(backend_url + "/api/health", backend)
        frontend = subprocess.Popen(
            [npm, "run", "dev", "--", "--port", str(args.frontend_port), "--strictPort"],
            cwd=str(ROOT / "apps" / "web"), env=env,
        )
        _wait_for(frontend_url, frontend)
        payload = {
            "workbench": frontend_url,
            "runtime": backend_url,
            "health": backend_url + "/api/health",
            "demo": demo,
            "mode": "test",
            "boundary": "local loopback only; fixture and real-corpus outputs remain explicitly labeled",
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
        if not args.no_open:
            webbrowser.open(frontend_url)
        while True:
            time.sleep(1)
            if backend.poll() is not None:
                raise RuntimeError("research runtime stopped")
            if frontend.poll() is not None:
                raise RuntimeError("Vite workbench stopped")
    except KeyboardInterrupt:
        pass
    finally:
        _stop(frontend)
        _stop(backend)


if __name__ == "__main__":
    main()
