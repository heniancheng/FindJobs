"""Manage the independently running local board service."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from werkzeug.serving import ThreadedWSGIServer

from .web import create_app


ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "data" / "service"


class LocalServer(ThreadedWSGIServer):
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


@contextmanager
def service_lock(port):
    """Hold the per-port lock throughout the server's lifetime."""
    lock_path = RUNTIME / f"{port}.lock"
    with lock_path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def state_path(port):
    return RUNTIME / f"{port}.json"


def read_state(port):
    try:
        state = json.loads(state_path(port).read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def request(port):
    with build_opener(ProxyHandler({})).open(f"http://127.0.0.1:{port}/", timeout=2) as response:
        return response.status


def serve(port, database, token, deadline):
    with service_lock(port):
        return serve_locked(port, database, token, deadline)


def serve_locked(port, database, token, deadline):
    state = state_path(port)
    stop_file = state.with_name(f"{port}.{token}.stop")
    temporary = state.with_name(f"{port}.{token}.tmp")
    server = None

    def watch_stop():
        while not stop_file.exists():
            time.sleep(0.2)
        server.shutdown()

    try:
        app = create_app(database)
        if time.time() > deadline or stop_file.exists():
            return 1
        server = LocalServer("127.0.0.1", port, app)
        if time.time() > deadline:
            return 1
        temporary.write_text(json.dumps({"token": token, "pid": os.getpid()}), encoding="utf-8")
        temporary.replace(state)
        threading.Thread(target=watch_stop, daemon=True).start()
        server.serve_forever()
    finally:
        if server is not None:
            server.server_close()
        if read_state(port).get("token") == token:
            state.unlink(missing_ok=True)
        temporary.unlink(missing_ok=True)
        stop_file.unlink(missing_ok=True)
    return 0


def start(port, database):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            raise RuntimeError(f"端口 {port} 已被占用，请选择其他端口。")
    except (ConnectionRefusedError, socket.timeout):
        pass
    RUNTIME.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(32)
    deadline = time.time() + 20
    log_path = RUNTIME / f"{port}.log"
    environment = os.environ.copy()
    environment["FINDJOBS_SERVICE_TOKEN"] = token
    options = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    with log_path.open("ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "findjobs.service", "serve", "--port", str(port),
             "--database", str(database), "--deadline", str(deadline)],
            cwd=ROOT, env=environment, stdin=subprocess.DEVNULL, stdout=log,
            stderr=subprocess.STDOUT, **options)
    ready = False
    try:
        while time.time() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"服务启动失败，请查看 {log_path}")
            if read_state(port).get("token") == token:
                try:
                    ready = (request(port) == 200 and process.poll() is None
                             and read_state(port).get("token") == token)
                except (OSError, URLError):
                    pass
                if ready:
                    print(f"http://127.0.0.1:{port}/")
                    return
            time.sleep(0.2)
        raise RuntimeError(f"服务启动超时，请查看 {log_path}")
    finally:
        if not ready and process.poll() is None:
            state_path(port).with_name(f"{port}.{token}.stop").touch()


def stop(port):
    RUNTIME.mkdir(parents=True, exist_ok=True)
    state = read_state(port)
    token = state.get("token")
    if not token:
        print("没有找到此端口的受管理服务。")
        return
    if not isinstance(token, str) or len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        raise RuntimeError("服务状态记录无效，请检查服务日志。")
    stop_file = state_path(port).with_name(f"{port}.{token}.stop")
    stop_file.touch()
    deadline = time.time() + 10
    while time.time() < deadline:
        if read_state(port).get("token") != token:
            stop_file.unlink(missing_ok=True)
            print("看板服务已停止。")
            return
        try:
            with service_lock(port):
                if read_state(port).get("token") == token:
                    state_path(port).unlink(missing_ok=True)
                stop_file.unlink(missing_ok=True)
                print("看板服务已停止。")
                return
        except OSError:
            pass
        time.sleep(0.2)
    raise RuntimeError("服务未在规定时间内退出，请检查服务日志。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", "stop", "serve"))
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--database", type=Path, default=ROOT / "data/findjobs.sqlite")
    parser.add_argument("--deadline", type=float)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口必须在 1 至 65535 之间。")
    try:
        if args.action == "start":
            start(args.port, args.database.resolve())
        elif args.action == "stop":
            stop(args.port)
        else:
            token = os.environ.pop("FINDJOBS_SERVICE_TOKEN")
            return serve(args.port, args.database.resolve(), token, args.deadline)
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, KeyError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
