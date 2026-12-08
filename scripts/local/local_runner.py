#!/usr/bin/env python3
"""Run iCourse Subscriber locally and publish its encrypted database."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlretrieve

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "icourse.db"
SENSEVOICE_DIR = ROOT / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
SENSEVOICE_ARCHIVE = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2"
ASR_RELEASE_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"


def run(*args: str, cwd: Path | None = None, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        args, cwd=cwd or ROOT, check=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def git_bytes(spec: str) -> bytes:
    return run("git", "show", spec, capture=True).stdout


def git_exists(spec: str) -> bool:
    return subprocess.run(
        ("git", "cat-file", "-e", spec), cwd=ROOT, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode == 0


def load_dotenv() -> None:
    """Load simple KEY=VALUE pairs without a further dependency."""
    path = ROOT / ".env"
    if not path.is_file():
        raise RuntimeError(f"{path} is missing. Copy .env.example to .env and fill it locally; never commit .env.")
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)
    stuid = os.environ.get("STUID") or os.environ.get("StuId", "")
    password = os.environ.get("UISPSW") or os.environ.get("UISPsw", "")
    os.environ.update({"STUID": stuid, "StuId": stuid, "UISPSW": password, "UISPsw": password})


def require_configuration() -> None:
    required = (
        "STUID", "UISPSW", "UIS_TOTP_SECRET", "COURSE_IDS",
        "SMTP_EMAIL", "SMTP_PASSWORD", "RECEIVER_EMAIL",
    )
    missing = [name for name in required if not os.environ.get(name, "").strip()]
    providers = ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY")
    if not any(os.environ.get(name, "").strip() for name in providers):
        missing.append("one LLM API key")
    if missing:
        raise RuntimeError("Missing .env values: " + ", ".join(missing))
    configured_ffmpeg = os.environ.get("FFMPEG_PATH", "").strip()
    if configured_ffmpeg:
        ffmpeg = Path(configured_ffmpeg)
        if not ffmpeg.is_file():
            raise RuntimeError(f"FFMPEG_PATH does not point to a file: {ffmpeg}")
        os.environ["PATH"] = str(ffmpeg.parent) + os.pathsep + os.environ.get("PATH", "")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is not on PATH. Install it first (see docs/local-run.md), then retry.")


def _safe_extract(archive: tarfile.TarFile, destination: Path) -> None:
    """Extract a model archive without allowing paths outside the repository."""
    root = destination.resolve()
    for member in archive.getmembers():
        target = (destination / member.name).resolve()
        if target != root and root not in target.parents:
            raise RuntimeError(f"Unsafe path in ASR model archive: {member.name}")
    archive.extractall(destination)


def ensure_asr_models() -> None:
    """Fetch the same ASR assets used by the GitHub Actions workflow, once."""
    model_file = SENSEVOICE_DIR / "model.int8.onnx"
    tokens_file = SENSEVOICE_DIR / "tokens.txt"
    vad_file = ROOT / "silero_vad.onnx"
    if model_file.is_file() and tokens_file.is_file() and vad_file.is_file():
        return

    print("ASR speech models are missing; downloading the official one-time model bundle...")
    with tempfile.TemporaryDirectory(prefix="icourse-asr-") as temp:
        temp_dir = Path(temp)
        if not (model_file.is_file() and tokens_file.is_file()):
            archive = temp_dir / SENSEVOICE_ARCHIVE
            urlretrieve(f"{ASR_RELEASE_URL}/{SENSEVOICE_ARCHIVE}", archive)
            with tarfile.open(archive, "r:bz2") as bundle:
                _safe_extract(bundle, ROOT)
        if not vad_file.is_file():
            urlretrieve(f"{ASR_RELEASE_URL}/silero_vad.onnx", vad_file)
    print("ASR speech models are ready.")


def fetch_data_branch() -> bool:
    result = subprocess.run(
        ("git", "fetch", "--depth=1", "origin", "+refs/heads/data:refs/remotes/origin/data"), cwd=ROOT,
    )
    if result.returncode == 0:
        return git_exists("origin/data")
    if git_exists("origin/data"):
        raise RuntimeError("Could not refresh the remote data branch; refusing to publish over a stale copy.")
    return False


def materialize_remote_shards(destination: Path) -> bool:
    if not git_exists("origin/data:data/icourse-index.enc"):
        return False
    shards = destination / "shards"
    shards.mkdir(parents=True, exist_ok=True)
    (destination / "icourse-index.enc").write_bytes(git_bytes("origin/data:data/icourse-index.enc"))
    paths = run("git", "ls-tree", "-r", "--name-only", "origin/data", capture=True).stdout.decode().splitlines()
    for path in paths:
        if path.startswith("data/shards/"):
            (shards / Path(path).name).write_bytes(git_bytes(f"origin/data:{path}"))
    return True


def import_legacy_database() -> bool:
    """One-time import for an older, non-sharded data branch."""
    from src.data.crypto_box import decrypt_with_fallback, is_gzip, is_sqlite

    for name, compressed in (("icourse.db.gz.enc", True), ("icourse.db.enc", False)):
        spec = f"origin/data:data/{name}"
        if not git_exists(spec):
            continue
        plaintext, _ = decrypt_with_fallback(
            git_bytes(spec), stuid=os.environ["STUID"], uispsw=os.environ["UISPSW"],
            dashscope=os.environ.get("DASHSCOPE_API_KEY", ""), smtp=os.environ.get("SMTP_PASSWORD", ""),
            validate=is_gzip if compressed else is_sqlite,
        )
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        DB_PATH.write_bytes(gzip.decompress(plaintext) if compressed else plaintext)
        print("Imported legacy encrypted database from the data branch.")
        return True
    return False


def restore_database_if_needed() -> None:
    if DB_PATH.exists():
        return
    if not fetch_data_branch():
        print("No remote data branch found; starting with a fresh local database.")
        return
    with tempfile.TemporaryDirectory(prefix="icourse-restore-") as temp:
        shard_dir = Path(temp) / "sharded"
        if materialize_remote_shards(shard_dir):
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            run(sys.executable, "scripts/db_shard.py", "reassemble", str(shard_dir), str(DB_PATH))
            print("Restored encrypted database from the data branch.")
        elif not import_legacy_database():
            print("No database found on the data branch; starting fresh.")


def file_hash(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def publish_database() -> None:
    if not DB_PATH.is_file():
        print("No local database to publish.")
        return
    fetch_data_branch()
    with tempfile.TemporaryDirectory(prefix="icourse-publish-") as temp:
        temp_root = Path(temp)
        deploy_db = DB_PATH
        remote_shards = temp_root / "remote-sharded"
        if git_exists("origin/data") and materialize_remote_shards(remote_shards):
            remote_db = temp_root / "remote.db"
            run(sys.executable, "scripts/db_shard.py", "reassemble", str(remote_shards), str(remote_db))
            run(sys.executable, "scripts/merge_db.py", str(DB_PATH), str(remote_db))
            deploy_db = remote_db
        output = temp_root / "sharded-out"
        run(sys.executable, "scripts/db_shard.py", "shard", str(deploy_db), str(output))

        publish_root = temp_root / "publish"
        shutil.copytree(output, publish_root / "data")
        remote_url = run("git", "config", "--get", "remote.origin.url", capture=True).stdout.decode().strip()
        if not remote_url:
            raise RuntimeError("origin remote is missing; cannot publish the encrypted database.")
        run("git", "init", "-q", str(publish_root))
        run("git", "checkout", "-q", "-b", "data", cwd=publish_root)
        run("git", "config", "user.name", "iCourse local runner", cwd=publish_root)
        run("git", "config", "user.email", "local-runner@users.noreply.github.com", cwd=publish_root)
        run("git", "add", "data", cwd=publish_root)
        run("git", "commit", "-q", "-m", "chore: update encrypted database (local runner)", cwd=publish_root)
        run("git", "remote", "add", "origin", remote_url, cwd=publish_root)
        run("git", "push", "--force", "origin", "HEAD:refs/heads/data", cwd=publish_root)
        print("Published encrypted database to the data branch.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sync-only", action="store_true", help="Publish an existing local database without logging in.")
    args = parser.parse_args()
    os.chdir(ROOT)
    load_dotenv()
    require_configuration()
    ensure_asr_models()
    if args.sync_only:
        publish_database()
        return 0
    restore_database_if_needed()
    before = file_hash(DB_PATH)
    result = subprocess.run((sys.executable, "-u", "main.py"), cwd=ROOT)
    after = file_hash(DB_PATH)
    if after and after != before:
        print("Local database changed; publishing encrypted update to GitHub.")
        publish_database()
    elif after:
        print("Database unchanged; nothing to publish.")
    return result.returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Local runner failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
