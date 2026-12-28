"""Exercise only the isolated, offscreen HTTPS launch path with a reserved DNS name."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from offline_fixture import APP, ROOT


def main(app=APP, out=None):
    if out is None:
        out = Path(tempfile.mkdtemp(dir=ROOT / ".build", prefix="desktop-origin-"))
    else:
        out.mkdir()
    print(out, flush=True)
    with tempfile.TemporaryDirectory(dir=out) as profile:
        env = {k: v for k, v in os.environ.items() if not k.startswith("BLOOD_MAIL_")}
        env.update(
            BLOOD_MAIL_URL="https://mail.example.org",
            BLOOD_MAIL_AUTH_PORT="34210",
            BLOOD_MAIL_RUN=profile,
            BLOOD_MAIL_MODE="verify",
            BLOOD_MAIL_SCENE="inbox",
            BLOOD_MAIL_KEYS="up",
        )
        for name, changes, options in [
            ("invalid-origin", {"BLOOD_MAIL_URL": "http://localhost:3000"}, []),
            ("invalid-port", {"BLOOD_MAIL_AUTH_PORT": "80"}, []),
            ("missing-output", {}, ["--headless-render"]),
            ("mixed-options", {}, ["--keychain"]),
        ]:
            result = subprocess.run(
                [app, "--check-server", *options], env={**env, **changes},
                capture_output=True, text=True, timeout=5,
            )
            if result.returncode != 7 or "BLOOD_MAIL_URL" not in result.stderr or list(Path(profile).iterdir()):
                raise AssertionError(f"Diagnostic did not reject {name}")
            print("diagnostic-" + name, "passed")

        notices = {
            "unavailable": "Could not reach Inbox Zero. Check your connection and try again.",
            "old-server": "This server needs an Inbox Zero update to support Blood Mail.",
            "disabled": "Blood Mail sign-in is disabled on this server. Ask the administrator to enable it.",
            "port-mismatch": "The server callback does not match local port 34210. Check BLOOD_MAIL_AUTH_PORT.",
        }
        for name, changes, options, expected in [
            ("bad-origin", {"BLOOD_MAIL_URL": "https://mail.example.org/path"}, [], None),
            ("insecure", {"BLOOD_MAIL_URL": "http://localhost:3000"}, [], None),
            ("bad-callback", {"BLOOD_MAIL_AUTH_PORT": "http://0.0.0.0:34210"}, [], None),
            ("disposable", {}, ["--disposable"], None),
            ("fixture", {}, [], None),
            ("welcome", {}, ["--memory-credentials"], "welcome"),
            ("cancel", {"BLOOD_MAIL_KEYS": "g,escape"}, ["--memory-credentials", "--simulate-disabled"], "welcome"),
            ("unavailable", {"BLOOD_MAIL_KEYS": "g"}, ["--memory-credentials"], "welcome"),
            ("old-server", {"BLOOD_MAIL_KEYS": "m"}, ["--memory-credentials", "--simulate-old-server"], "welcome"),
            ("disabled", {"BLOOD_MAIL_KEYS": "g"}, ["--memory-credentials", "--simulate-disabled"], "welcome"),
            ("port-mismatch", {"BLOOD_MAIL_KEYS": "m"}, ["--memory-credentials", "--simulate-port-mismatch"], "welcome"),
            ("locked", {}, ["--memory-credentials", "--simulate-locked"], "locked"),
        ]:
            image = out / f"{name}.png"
            args = options if name == "fixture" or expected else [*options, "--memory-credentials"]
            result = subprocess.run(
                [app, "--https", "--headless-render", image, "--frames", "2", *args],
                env={**env, **changes}, capture_output=True, text=True, timeout=15,
            )
            log = result.stdout + result.stderr
            (out / f"{name}.log").write_text(log)
            if expected:
                if result.returncode or not image.is_file() or f"panel={expected}" not in log:
                    raise AssertionError(name)
            elif result.returncode != 7 or image.exists():
                raise AssertionError(name)
            if name == "cancel" and ("Login notice=" in log or image.read_bytes() != (out / "welcome.png").read_bytes()):
                raise AssertionError("Cancellation did not restore the initial sign-in screen")
            if name in notices:
                digest = hashlib.sha256(notices[name].encode()).hexdigest()
                if f"Login notice={digest}" not in log or image.read_bytes() == (out / "welcome.png").read_bytes():
                    raise AssertionError(f"Missing sign-in explanation for {name}")
            if list(Path(profile).iterdir()):
                raise AssertionError("Unexpected profile writes")
            print(name, "passed")

        verify_setup(app, out, env)


def verify_setup(app, out, env):
    profile = Path(env["BLOOD_MAIL_RUN"]) / "guided"
    config = profile / "server.json"
    first = {"origin": "https://inbox.example.org", "port": "34210"}
    edited = {**first, "port": "48120"}
    enter = "click:450:370,type:"
    edit = "click:620:525"
    port = "click:480:462,cmd-a,type:"
    env = {k: v for k, v in env.items() if k not in ("BLOOD_MAIL_URL", "BLOOD_MAIL_AUTH_PORT")}
    for name, keys, panel, saved in [
        ("first", "up", "setup", None),
        ("insecure", enter + "http://localhost:3000,enter", "setup", None),
        ("invalid-port", enter + "https://inbox.example.org," + port + "80,enter", "setup", None),
        ("save", enter + "https://Inbox.example.org/,click:600:550", "welcome", first),
        ("restart", "up", "welcome", first),
        ("edit", edit, "setup", first),
        ("invalid-edit", edit + "," + port + "65536,enter", "setup", first),
        ("change", edit + "," + port + "48120,enter", "welcome", edited),
        ("reopen", edit, "setup", edited),
        ("connect", "g", "welcome", edited),
    ]:
        image = out / f"setup-{name}.png"
        result = subprocess.run(
            [app, "--setup", "--memory-credentials", "--headless-render", image, "--frames", "2"],
            env={**env, "BLOOD_MAIL_RUN": str(profile), "BLOOD_MAIL_KEYS": keys},
            capture_output=True, text=True, timeout=15, check=True,
        )
        log = result.stdout + result.stderr
        image.with_suffix(".log").write_text(log)
        if not image.is_file() or f"panel={panel} " not in log:
            raise AssertionError(f"Unexpected screen after {name}")
        if saved is None:
            if profile.exists() and list(profile.iterdir()):
                raise AssertionError(f"Unexpected profile write after {name}")
        elif list(profile.iterdir()) != [config] or json.loads(config.read_text()) != saved:
            raise AssertionError(f"Incorrect persisted profile after {name}")
        if name == "restart" and image.read_bytes() != (out / "setup-save.png").read_bytes():
            raise AssertionError("Profile did not reopen at the same server")
        if name == "connect" and "Login notice=" not in log:
            raise AssertionError("Missing failed compatibility check")
        print("setup-" + name, "passed")


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
