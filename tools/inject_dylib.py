#!/usr/bin/env python3
"""Add one LC_LOAD_DYLIB command in existing __TEXT load-command slack."""

from __future__ import annotations

import argparse
import os
import stat
import struct
import sys
from pathlib import Path

from macho_info import CPU_TYPE_ARM64, DYLIB_COMMANDS, LC_LOAD_DYLIB, MachOError, parse_macho

DEFAULT_INSTALL_NAME = "@executable_path/Frameworks/CounterFlame.dylib"
LC_LOAD_DYLIB_TIMESTAMP = 0
DYLIB_VERSION = 0x00010000


def make_load_dylib_command(install_name: str) -> bytes:
    encoded_name = install_name.encode("utf-8")
    if not encoded_name or b"\0" in encoded_name:
        raise MachOError("install name must be non-empty and contain no NUL bytes")

    unpadded_size = 24 + len(encoded_name) + 1
    cmdsize = (unpadded_size + 7) & ~7
    command = bytearray(cmdsize)
    struct.pack_into(
        "<6I",
        command,
        0,
        LC_LOAD_DYLIB,
        cmdsize,
        24,
        LC_LOAD_DYLIB_TIMESTAMP,
        DYLIB_VERSION,
        DYLIB_VERSION,
    )
    command[24 : 24 + len(encoded_name)] = encoded_name
    return bytes(command)


def inject_bytes(data: bytes, install_name: str = DEFAULT_INSTALL_NAME) -> bytes:
    info = parse_macho(data)
    if info["cputype"] != CPU_TYPE_ARM64:
        raise MachOError("only thin arm64 Mach-O executables are supported")

    command = make_load_dylib_command(install_name)
    if any(
        entry.get("dylib_name") == install_name
        for entry in info["commands"]
        if entry["cmd"] in DYLIB_COMMANDS
    ):
        raise MachOError(f"load command already exists: {install_name}")

    boundary = info["text_section_boundary"]
    if boundary is None:
        raise MachOError("no non-zero __TEXT section fileoff found; refusing to guess slack")

    commands_end = info["commands_end"]
    slack = boundary - commands_end
    if slack < len(command):
        raise MachOError(
            f"insufficient __TEXT load-command slack: need {len(command)} bytes, have {slack}"
        )

    patched = bytearray(data)
    patched[commands_end:boundary] = bytes(slack)
    patched[commands_end : commands_end + len(command)] = command
    struct.pack_into("<I", patched, 16, info["ncmds"] + 1)
    struct.pack_into("<I", patched, 20, info["sizeofcmds"] + len(command))

    if len(patched) != len(data):
        raise MachOError("internal error: injection changed the Mach-O file size")
    return bytes(patched)


def patch_file(path: Path, install_name: str) -> None:
    original = path.read_bytes()
    patched = inject_bytes(original, install_name)
    mode = stat.S_IMODE(path.stat().st_mode)
    temporary = path.with_name(path.name + ".cf-tmp")
    try:
        temporary.write_bytes(patched)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path, help="CounterFlame Mach-O executable to patch in place")
    parser.add_argument("--install-name", default=DEFAULT_INSTALL_NAME)
    args = parser.parse_args()

    try:
        patch_file(args.executable, args.install_name)
    except (OSError, MachOError) as error:
        print(f"inject_dylib: {error}", file=sys.stderr)
        return 1

    print(f"Added LC_LOAD_DYLIB: {args.install_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
