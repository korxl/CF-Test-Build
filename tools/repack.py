#!/usr/bin/env python3
"""Build an unsigned, dylib-injected IPA without modifying the input IPA."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WORK_ROOT = Path("/work")
DEFAULT_DYLIB = ROOT / ".theos" / "obj" / "arm64" / "CounterFlame.dylib"


class RepackError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_checked(command: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def first_unzip_member(ipa: Path) -> str:
    listing = run_checked(["unzip", "-l", str(ipa)]).stdout
    entries: list[str] = []
    inside_listing = False
    for line in listing.splitlines():
        if re.fullmatch(r"\s*-{3,}\s*", line):
            if not inside_listing:
                inside_listing = True
            else:
                break
            continue
        if not inside_listing or not line.strip():
            continue
        fields = line.split(maxsplit=3)
        if len(fields) == 4 and fields[0].isdigit():
            entries.append(fields[3])
    if not entries:
        raise RepackError("unzip -l returned no archive members")
    return entries[0]


def repack(input_ipa: Path, dylib: Path, work_root: Path) -> Path:
    input_ipa = input_ipa.resolve()
    dylib = dylib.resolve()
    base_dir = work_root / "base"
    build_dir = work_root / "build"
    output_dir = work_root / "out"
    output_ipa = output_dir / "CounterFlame-modded.ipa"

    if not input_ipa.is_file():
        raise RepackError(f"input IPA not found: {input_ipa}")
    if not dylib.is_file():
        raise RepackError(f"built dylib not found: {dylib}")
    if not work_root.is_absolute():
        raise RepackError("work root must be an absolute path")
    if input_ipa == output_ipa.resolve():
        raise RepackError("input and output IPA paths must differ")

    work_root.mkdir(parents=True, exist_ok=True)
    base_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)
    if any(build_dir.iterdir()):
        raise RepackError(f"build directory is not empty; move its contents before retrying: {build_dir}")

    source_hash = sha256(input_ipa)
    working_copy = build_dir / "CounterFlame-source.ipa"
    shutil.copy2(input_ipa, working_copy)

    try:
        run_checked(["unzip", "-q", str(working_copy), "-d", str(build_dir)])
        app = build_dir / "Payload" / "CounterFlame.app"
        executable = app / "CounterFlame"
        frameworks = app / "Frameworks"
        if not app.is_dir() or not executable.is_file():
            raise RepackError("input IPA does not contain Payload/CounterFlame.app/CounterFlame")

        frameworks.mkdir(parents=True, exist_ok=True)
        installed_dylib = frameworks / "CounterFlame.dylib"
        if installed_dylib.exists():
            raise RepackError(f"refusing to overwrite an existing app file: {installed_dylib}")
        shutil.copy2(dylib, installed_dylib)

        executable_backup = build_dir / "CounterFlame.executable.before"
        shutil.copy2(executable, executable_backup)
        tools = ROOT / "tools"
        run_checked([sys.executable, str(tools / "macho_info.py"), "--require-arm64", str(executable)])
        run_checked([sys.executable, str(tools / "inject_dylib.py"), str(executable)])
        run_checked(
            [
                sys.executable,
                str(tools / "verify_macho.py"),
                str(executable_backup),
                str(executable),
            ]
        )

        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=".CounterFlame-modded-", suffix=".ipa", dir=output_dir
        )
        os.close(file_descriptor)
        temporary_output = Path(temporary_name)
        temporary_output.unlink()
        try:
            run_checked(["zip", "-0", "-r", str(temporary_output), "Payload"], cwd=build_dir)
            first_member = first_unzip_member(temporary_output)
            if first_member != "Payload/":
                raise RepackError(f"first ZIP entry must be Payload/, got {first_member!r}")
            os.replace(temporary_output, output_ipa)
        finally:
            if temporary_output.exists():
                temporary_output.unlink()

        if sha256(input_ipa) != source_hash:
            raise RepackError("input IPA changed during repack; refusing to report success")
        return output_ipa
    except subprocess.CalledProcessError as error:
        details = error.stderr.strip() or error.stdout.strip() or str(error)
        raise RepackError(f"command failed ({error.returncode}): {details}") from error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="original IPA; default: /work/base/CounterFlame.ipa")
    parser.add_argument("--dylib", type=Path, default=DEFAULT_DYLIB)
    parser.add_argument("--work-root", type=Path, default=DEFAULT_WORK_ROOT)
    args = parser.parse_args()

    input_ipa = args.input or (args.work_root / "base" / "CounterFlame.ipa")
    try:
        output = repack(input_ipa, args.dylib, args.work_root)
    except (OSError, RepackError) as error:
        print(f"repack: {error}", file=sys.stderr)
        return 1

    print(f"Unsigned IPA created: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
