"""Isolated synthetic cache for native input and retention measurements."""

import hashlib
import os
import secrets
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from headless import require

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / ".build/Blood Mail.app/Contents/MacOS/BloodMail"


@contextmanager
def seeded_mailbox(seed, out, size, *, html=False, reader=False, splits=False, accounts=False, document=False, mixed=False, inline_png=None):
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        auth = Path(tmp) / "auth.json"
        auth.write_text(
            '{"cookies":[{"name":"better-auth.session_token","value":"synthetic-benchmark","domain":"localhost"}]}'
        )
        env = {k: v for k, v in os.environ.items() if not k.startswith("BLOOD_MAIL_")}
        env.update(
            BLOOD_MAIL_RUN=tmp,
            BLOOD_MAIL_AUTH=str(auth),
            BLOOD_MAIL_OFFLINE="1",
            BLOOD_MAIL_CACHE_KEY=secrets.token_hex(32),
            BLOOD_MAIL_SCENE="inbox",
            BLOOD_MAIL_URL="http://localhost:1",
        )
        mode = "seed-html" if html else "seed"
        if reader:
            mode = "seed-reader"
        if splits:
            mode = "seed-splits"
        if accounts:
            mode = "seed-accounts"
        if document:
            mode = "seed-document"
        if mixed:
            mode = "seed-mixed"
        args = [seed, str(size), "1", mode]
        if inline_png is not None:
            require(document or mixed, "Inline image requires a document fixture")
            args.append(inline_png)
        subprocess.run(args, env=env, check=True, timeout=45)
        yield env


def cache_records(folder, accounts=1):
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob("mail-*.bmc")}
    require(len(files) >= accounts + 1, "Missing seeded mailboxes or active account")
    return files
