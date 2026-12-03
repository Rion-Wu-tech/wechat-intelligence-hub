#!/usr/bin/env python3
"""Prepare pinned, patched Windows provider source locally. Never run or install a provider."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import subprocess
import tarfile

HERE = Path(__file__).resolve().parent


def unpack(archive: Path, destination: Path) -> None:
    with tarfile.open(archive, "r:") as bundle:
        members = bundle.getmembers()
        total = 0
        seen = set()
        for member in members:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or ".git" in path.parts:
                raise ValueError("unsafe_archive_path")
            if not path.parts or path in seen or not (member.isfile() or member.isdir()):
                raise ValueError("unsupported_archive_entry")
            seen.add(path)
            total += member.size
            if total > 50 * 1024 * 1024:
                raise ValueError("archive_too_large")
        for member in members:
            target = destination / member.name
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True, mode=0o700)
            else:
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with target.open("xb") as output, bundle.extractfile(member) as source:
                    while True:
                        chunk = source.read(65536)
                        if not chunk:
                            break
                        output.write(chunk)
                if platform.system() != "Windows":
                    target.chmod(0o700 if member.mode & 0o111 else 0o600)


def prepare(source: Path, out: Path) -> dict:
    manifest = json.loads((HERE / "candidate.json").read_text(encoding="utf-8"))
    filename = manifest["patch"]
    if Path(filename).name != filename or not filename.endswith(".patch"):
        raise ValueError("candidate_patch_path_invalid")
    patch = HERE / filename
    if hashlib.sha256(patch.read_bytes()).hexdigest() != manifest["patch_sha256"]:
        raise ValueError("candidate_patch_digest_mismatch")

    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    for key in list(env):
        if key.startswith("GIT_") and key not in {"GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"}:
            del env[key]

    def git(*args: str, cwd: Path | None = None) -> str:
        return subprocess.run(
            ["git", *args], cwd=cwd, env=env, check=True,
            capture_output=True, text=True, timeout=30,
        ).stdout.strip()

    source = source.resolve(strict=True)
    base = manifest["base_commit"]
    if git("-C", str(source), "rev-parse", "--verify", base + "^{commit}") != base:
        raise ValueError("candidate_base_commit_mismatch")
    if os.path.lexists(out):
        raise ValueError("candidate_output_already_exists")
    out.mkdir(mode=0o700)
    out = out.resolve(strict=True)
    archive = out / "upstream.tar"
    work = out / "source"
    work.mkdir(mode=0o700)
    git("-C", str(source), "archive", "--format=tar", "--output=" + str(archive), base)
    unpack(archive, work)
    archive.unlink()
    git("init", "--quiet", str(work))
    git("apply", "--check", "--whitespace=error", str(patch), cwd=work)
    git("apply", "--whitespace=error", str(patch), cwd=work)

    entrypoint = work / manifest["entrypoint"]
    entrypoint_sha256 = hashlib.sha256(entrypoint.read_bytes()).hexdigest()
    expected = manifest.get("expected_entrypoint_sha256", "")
    if expected and entrypoint_sha256 != expected:
        raise ValueError("candidate_entrypoint_digest_mismatch")

    receipt = dict(
        manifest,
        source_prepared=True,
        provider_executed=False,
        installed=False,
        source_hashes={
            manifest["entrypoint"]: entrypoint_sha256,
            "LICENSE": hashlib.sha256((work / "LICENSE").read_bytes()).hexdigest(),
        },
    )
    (out / "candidate-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Existing local upstream git clone")
    parser.add_argument("--out", type=Path, required=True, help="New private directory; parent must exist")
    args = parser.parse_args()
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        parser.error("Prepare as a normal user, not root")
    receipt = prepare(args.source, args.out)
    print(json.dumps({
        key: receipt[key]
        for key in ("status", "source_prepared", "provider_executed", "installed", "source_hashes")
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
