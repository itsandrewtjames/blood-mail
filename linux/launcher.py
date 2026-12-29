#!/usr/bin/python3 -B
"""One native Blood Mail process per desktop session."""

import fcntl
import hmac
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from gmail import Gmail

ROOT = Path(__file__).resolve().parent


def parse_link(url):
    if url == "--compose":
        return {}
    if len(url) > 65535 or any(ord(c) < 32 for c in url):
        raise ValueError("Invalid mail link")
    link = urlsplit(url)
    if link.scheme != "mailto" or link.netloc or link.fragment:
        raise ValueError("Expected mailto link")
    fields = {"to": unquote(link.path, errors="strict")}
    for pair in link.query.split("&"):
        name, _, value = pair.partition("=")
        name = unquote(name).lower()
        if name in ("to", "cc", "bcc", "subject", "body"):
            value = unquote(value, errors="strict")
            if name in ("to", "cc", "bcc") and fields.get(name):
                value = fields[name] + ", " + value
            fields[name] = value
    for key, value in fields.items():
        if "\0" in value or (
            key != "body" and any(ord(c) < 32 or ord(c) == 127 for c in value)
        ):
            raise ValueError("Invalid character in mail link")
    if "body" in fields:
        fields["body"] = fields["body"].replace("\r\n", "\n")
    return fields


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def dispatch(self):
        if not hmac.compare_digest(
            self.headers.get("Cookie", ""), self.server.cookie
        ) or self.headers.get("Origin"):
            self.send_error(403)
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 <= n <= 16000000:
                raise ValueError()
            body = self.rfile.read(n)
            data = json.loads(body) if n else {}
            result = self.server.gmail.handle(self.command, self.path, data)
            payload = json.dumps(result, ensure_ascii=False).encode()
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            subprocess.SubprocessError,
            OSError,
        ) as e:
            print(
                "Gmail request failed:",
                self.command,
                self.path.split("?")[0][:90],
                type(e).__name__,
                file=sys.stderr,
            )
            self.send_error(422)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_PUT = do_POST = do_DELETE = do_PATCH = dispatch


def run_gmail(binary, provider, address, env, runtime):
    with (
        tempfile.TemporaryDirectory(dir=runtime) as tmp,
        HTTPServer(("127.0.0.1", 0), Handler) as server,
    ):
        token = secrets.token_hex(32)
        name = "better-auth.session_token"
        server.cookie = name + "=" + token
        server.gmail = Gmail(provider, address)
        auth = Path(tmp) / "session"
        auth.write_text(
            json.dumps(
                {"cookies": [{"name": name, "value": token, "domain": "localhost"}]}
            )
        )
        env.update(
            BLOOD_MAIL_RUN=tmp,
            BLOOD_MAIL_URL="http://localhost:" + str(server.server_port),
            BLOOD_MAIL_AUTH=str(auth),
            BLOOD_MAIL_CACHE_KEY=secrets.token_hex(32),
        )
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            return subprocess.call([binary], env=env)
        finally:
            server.shutdown()
            worker.join()


def main(args):
    os.umask(0o077)
    runtime = Path(os.environ["XDG_RUNTIME_DIR"]) / "blood-mail"
    runtime.mkdir(mode=0o700, exist_ok=True)
    if (
        runtime.is_symlink()
        or runtime.stat().st_uid != os.getuid()
        or runtime.stat().st_mode & 0o077
    ):
        raise PermissionError("Unsafe runtime directory")
    link = runtime / "compose.json"
    if args and args != ["--inbox-zero"]:
        if len(args) != 1:
            raise ValueError("Open one link at a time")
        fields = parse_link(args[0])
        with tempfile.NamedTemporaryFile(dir=runtime, mode="w") as f:
            json.dump(fields, f)
            f.flush()
            try:
                os.link(f.name, link)
            except FileExistsError:
                subprocess.run(
                    [
                        "notify-send",
                        "Blood Mail",
                        "Finish the pending draft before opening another link.",
                    ],
                    check=False,
                )
                return 1
    lock = (runtime / "instance").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            subprocess.run(
                ["hyprctl", "dispatch", 'hl.dsp.focus({window="class:^blood-mail$"})'],
                check=False,
            )
        return 0
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLOOD_MAIL_")}
    env["BLOOD_MAIL_COMPOSE"] = str(link)
    provider = ROOT / "bloodmail-gmail"
    binary = ROOT / "blood-mail"
    if provider.is_file() and args != ["--inbox-zero"]:
        accounts = json.loads(subprocess.check_output([provider, "accounts"]))[
            "accounts"
        ]
        if accounts:
            return run_gmail(binary, provider, accounts[0], env, runtime)
    return subprocess.call([binary], env=env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
