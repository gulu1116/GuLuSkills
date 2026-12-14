"""Read-only local diagnostics; never reads passwords, cookies, or public links."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import urllib.error
import urllib.request


def http_status(opener, url):
    try:
        with opener.open(url, timeout=4) as response:
            return {"status": response.status}
    except urllib.error.HTTPError as error:
        return {"status": error.code}
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {"error": str(getattr(error, "reason", error))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--port", type=int, default=3091)
    args = parser.parse_args()
    if not args.project.is_dir():
        parser.error("Project directory does not exist")
    if not 1 <= args.port <= 65535:
        parser.error("Port must be in 1..65535")

    project = args.project.resolve()
    files = ["server.mjs", "desktop-client.mjs", "public/index.html", "public/app.js"]
    report = {"project": str(project), "files": {name: (project / name).is_file() for name in files}}
    state = project / ".state"
    report["privateConfigPresent"] = {
        name: (state / name).is_file()
        for name in ["credentials.json", "desktop-config.json", "public-config.json"]
    }
    config = state / "desktop-config.json"
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
            server_path = data.get("serverPath")
            report["desktopAdapter"] = {
                "fileExists": isinstance(server_path, str) and Path(server_path).is_file(),
                "hasCallerBinding": bool(data.get("callerThreadId")),
            }
        except (ValueError, OSError) as error:
            report["desktopAdapter"] = {"configErrorType": type(error).__name__}

    executable = shutil.which("codex")
    report["codexFound"] = bool(executable)
    if executable:
        try:
            result = subprocess.run(
                [executable, "--version"], capture_output=True, text=True,
                timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            report["codexVersion"] = result.stdout.strip()[:160]
        except (OSError, subprocess.TimeoutExpired) as error:
            report["codexVersionErrorType"] = type(error).__name__

    if os.name == "nt":
        try:
            report["desktopPipeCount"] = sum(
                name.startswith("codex-app-tools-") for name in os.listdir("\\\\.\\pipe\\")
            )
        except OSError as error:
            report["desktopPipeErrorType"] = type(error).__name__
    else:
        report["desktopPipeCheck"] = "Windows-only; inspect this platform's adapter transport"

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = f"http://127.0.0.1:{args.port}"
    report["localPage"] = http_status(opener, base + "/")
    report["unauthenticatedAPI"] = http_status(opener, base + "/api/status")
    report["expectedLoginGate"] = report["unauthenticatedAPI"].get("status") == 401
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
