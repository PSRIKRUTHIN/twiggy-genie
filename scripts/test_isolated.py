"""Run local tests on a disposable loopback MongoDB replica set. No dotenv or inference."""
import asyncio
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pymongo
import uvicorn


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run(binary, browser_python=None):
    db_port = port()
    api_port = port()
    host = f"127.0.0.1:{db_port}"
    base = f"http://127.0.0.1:{api_port}"
    with tempfile.TemporaryDirectory(prefix="twiggy-test-") as folder:
        process = subprocess.Popen([
            binary, "--bind_ip", "127.0.0.1", "--port", str(db_port), "--dbpath", folder,
            "--replSet", "twiggytest", "--logpath", str(Path(folder) / "test.log"),
        ], stdout=subprocess.DEVNULL)
        try:
            with pymongo.MongoClient(host, directConnection=True, serverSelectionTimeoutMS=15000) as client:
                client.admin.command("replSetInitiate", {"_id": "twiggytest",
                                     "members": [{"_id": 0, "host": host}]})
                for _ in range(100):
                    if client.admin.command("hello")["isWritablePrimary"]:
                        break
                    time.sleep(.2)
                else:
                    raise RuntimeError("Test replica set unavailable")
            os.environ.update(TWIGGY_ISOLATED="1", DEBUG="false", APP_ENV="test", GROQ_API_KEY="",
                              JWT_SECRET=secrets.token_urlsafe(48), TEST_BACKEND_URL=base,
                              MONGODB_URI=f"mongodb://{host}/?replicaSet=twiggytest",
                              MONGODB_DB_NAME="twiggy_test_" + secrets.token_hex(6),
                              MCP_SERVER_URL=base + "/mcp")
            from backend.config import Settings
            Settings.model_config["env_file"] = None
            from scripts.seed_database import seed
            asyncio.run(seed())
            from backend.main import app
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=api_port,
                                                   log_level="warning", access_log=False))
            worker = threading.Thread(target=server.run, daemon=True)
            worker.start()
            try:
                for _ in range(150):
                    if server.started:
                        if browser_python:
                            return subprocess.call([browser_python, "scripts/browser_check.py"])
                        return subprocess.call([sys.executable, "-m", "pytest", "backend/tests",
                                                "-v", "--tb=short", "-p", "no:cacheprovider"])
                    time.sleep(.1)
                raise RuntimeError("Test backend unavailable")
            finally:
                server.should_exit = True
                worker.join(10)
        finally:
            process.terminate()
            process.wait(timeout=20)


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None))
