#!/usr/bin/env python3
"""Verify that dylib injection changed only the Mach-O header counts and slack."""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path
from typing import Any

from inject_dylib import DEFAULT_INSTALL_NAME, inject_bytes, make_load_dylib_command
from macho_info import (
    CPU_TYPE_ARM64,
    LC_CODE_SIGNATURE,
    LC_LOAD_DYLIB,
    MachOError,
    parse_macho,
)


def _signature_commands(info: dict[str, Any]) -> list[dict[str, Any]]:
    return [command for command in info["commands"] if command["cmd"] == LC_CODE_SIGNATURE]


def verify(before: bytes, after: bytes, install_name: str = DEFAULT_INSTALL_NAME) -> None:
    if len(before) != len(after):
        raise MachOError(f"Mach-O file size changed: {len(before)} -> {len(after)}")
    if len(before) < 32 or before[:16] != after[:16] or before[24:32] != after[24:32]:
        raise MachOError("Mach-O header changed outside ncmds and sizeofcmds")

    before_info = parse_macho(before)
    after_info = parse_macho(after)
    if before_info["cputype"] != CPU_TYPE_ARM64:
        raise MachOError("original executable is not arm64")
    if after_info["ncmds"] != before_info["ncmds"] + 1:
        raise MachOError("ncmds did not increase by exactly one")

    expected_command = make_load_dylib_command(install_name)
    if after_info["sizeofcmds"] != before_info["sizeofcmds"] + len(expected_command):
        raise MachOError("sizeofcmds did not increase by the new command size")
    if len(after_info["commands"]) != len(before_info["commands"]) + 1:
        raise MachOError("load-command count does not match the header")

    for index, before_command in enumerate(before_info["commands"]):
        after_command = after_info["commands"][index]
        if before_command["raw"] != after_command["raw"]:
            raise MachOError(f"existing load command {index} changed or moved")

    added = after_info["commands"][-1]
    if added["cmd"] != LC_LOAD_DYLIB or added.get("dylib_name") != install_name:
        raise MachOError("expected LC_LOAD_DYLIB was not appended")
    if added["raw"] != expected_command:
        raise MachOError("new LC_LOAD_DYLIB fields or padding do not match the specification")

    before_signatures = _signature_commands(before_info)
    after_signatures = _signature_commands(after_info)
    if not before_signatures:
        raise MachOError("original executable has no LC_CODE_SIGNATURE to preserve")
    if [item["raw"] for item in before_signatures] != [item["raw"] for item in after_signatures]:
        raise MachOError("LC_CODE_SIGNATURE was removed or modified")

    boundary = before_info["text_section_boundary"]
    if boundary is None:
        raise MachOError("original executable has no __TEXT section boundary")
    commands_end = before_info["commands_end"]
    if before[32:commands_end] != after[32:commands_end]:
        raise MachOError("bytes in the original load-command area changed")
    if before[boundary:] != after[boundary:]:
        raise MachOError("bytes at or after the first __TEXT section changed")


def _synthetic_macho() -> bytes:
    segment = bytearray(152)
    struct.pack_into("<II", segment, 0, 0x19, len(segment))
    segment[8:24] = b"__TEXT\0".ljust(16, b"\0")
    struct.pack_into("<QQQQiiII", segment, 24, 0x100000000, 320, 0, 320, 7, 5, 1, 0)
    section_offset = 72
    segment[section_offset : section_offset + 16] = b"__text\0".ljust(16, b"\0")
    segment[section_offset + 16 : section_offset + 32] = b"__TEXT\0".ljust(16, b"\0")
    struct.pack_into("<QQIIIII", segment, section_offset + 32, 0x100000100, 16, 320, 2, 0, 0, 0)

    signature = bytearray(16)
    struct.pack_into("<IIII", signature, 0, LC_CODE_SIGNATURE, 16, 400, 16)

    image = bytearray(512)
    struct.pack_into("<8I", image, 0, 0xFEEDFACF, CPU_TYPE_ARM64, 0, 2, 2, len(segment) + len(signature), 0, 0)
    image[32 : 32 + len(segment)] = segment
    image[32 + len(segment) : 32 + len(segment) + len(signature)] = signature
    image[400:416] = b"0123456789abcdef"
    return bytes(image)


def self_test() -> None:
    before = _synthetic_macho()
    after = inject_bytes(before, DEFAULT_INSTALL_NAME)
    verify(before, after, DEFAULT_INSTALL_NAME)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", nargs="?", type=Path, help="unmodified executable backup")
    parser.add_argument("after", nargs="?", type=Path, help="patched executable")
    parser.add_argument("--install-name", default=DEFAULT_INSTALL_NAME)
    parser.add_argument("--self-test", action="store_true", help="run checks against a synthetic Mach-O fixture")
    args = parser.parse_args()

    try:
        if args.self_test:
            self_test()
            print("Mach-O verifier self-test: PASS")
            return 0
        if args.before is None or args.after is None:
            parser.error("before and after are required unless --self-test is used")
        verify(args.before.read_bytes(), args.after.read_bytes(), args.install_name)
    except (OSError, MachOError) as error:
        print(f"verify_macho: {error}", file=sys.stderr)
        return 1

    print("Mach-O verification: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
