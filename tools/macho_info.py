#!/usr/bin/env python3
"""Inspect a thin 64-bit Mach-O executable and its load commands."""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any

MAGIC_64 = 0xFEEDFACF
CPU_TYPE_ARM64 = 0x0100000C
HEADER_SIZE = 32
LC_SEGMENT_64 = 0x19
LC_LOAD_DYLIB = 0x0C
LC_CODE_SIGNATURE = 0x1D

DYLIB_COMMANDS = {
    0x0C: "LC_LOAD_DYLIB",
    0x0D: "LC_ID_DYLIB",
    0x18: "LC_LOAD_WEAK_DYLIB",
    0x1F: "LC_REEXPORT_DYLIB",
    0x20: "LC_LAZY_LOAD_DYLIB",
    0x80000018: "LC_LOAD_WEAK_DYLIB",
    0x8000001F: "LC_REEXPORT_DYLIB",
    0x80000023: "LC_LOAD_UPWARD_DYLIB",
}

COMMAND_NAMES = {
    0x01: "LC_SEGMENT",
    0x02: "LC_SYMTAB",
    0x0C: "LC_LOAD_DYLIB",
    0x0D: "LC_ID_DYLIB",
    0x18: "LC_LOAD_WEAK_DYLIB",
    0x19: "LC_SEGMENT_64",
    0x1D: "LC_CODE_SIGNATURE",
    0x1F: "LC_REEXPORT_DYLIB",
    0x20: "LC_LAZY_LOAD_DYLIB",
    0x24: "LC_VERSION_MIN_MACOSX",
    0x25: "LC_VERSION_MIN_IPHONEOS",
    0x26: "LC_FUNCTION_STARTS",
    0x27: "LC_DYLD_ENVIRONMENT",
    0x2A: "LC_SOURCE_VERSION",
    0x31: "LC_NOTE",
    0x32: "LC_BUILD_VERSION",
    0x80000018: "LC_LOAD_WEAK_DYLIB",
    0x8000001F: "LC_REEXPORT_DYLIB",
    0x80000023: "LC_LOAD_UPWARD_DYLIB",
}


class MachOError(ValueError):
    """Raised when a file is not a supported or well-formed Mach-O image."""


def _cstring(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("utf-8", errors="replace")


def parse_macho(data: bytes) -> dict[str, Any]:
    if len(data) < HEADER_SIZE:
        raise MachOError("file is shorter than a 64-bit Mach-O header")

    magic = struct.unpack_from("<I", data, 0)[0]
    if magic != MAGIC_64:
        raise MachOError(f"expected little-endian MH_MAGIC_64, got 0x{magic:08x}")

    cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, reserved = struct.unpack_from(
        "<7I", data, 4
    )
    commands_end = HEADER_SIZE + sizeofcmds
    if commands_end > len(data):
        raise MachOError("load-command area extends past end of file")

    commands: list[dict[str, Any]] = []
    text_section_fileoffs: list[int] = []
    offset = HEADER_SIZE

    for index in range(ncmds):
        if offset + 8 > commands_end:
            raise MachOError(f"load command {index} has no complete command header")

        cmd, cmdsize = struct.unpack_from("<II", data, offset)
        if cmdsize < 8 or cmdsize % 8 != 0:
            raise MachOError(f"load command {index} has invalid cmdsize {cmdsize}")
        command_end = offset + cmdsize
        if command_end > commands_end:
            raise MachOError(f"load command {index} extends past sizeofcmds")

        entry: dict[str, Any] = {
            "cmd": cmd,
            "cmdsize": cmdsize,
            "offset": offset,
            "name": COMMAND_NAMES.get(cmd, f"0x{cmd:08x}"),
            "raw": data[offset:command_end],
        }

        if cmd in DYLIB_COMMANDS:
            if cmdsize < 24:
                raise MachOError(f"{entry['name']} is shorter than dylib_command")
            name_offset = struct.unpack_from("<I", data, offset + 8)[0]
            if name_offset < 24 or name_offset >= cmdsize:
                raise MachOError(f"{entry['name']} has an invalid name offset")
            entry["dylib_name"] = _cstring(data[offset + name_offset : command_end])

        if cmd == LC_SEGMENT_64:
            if cmdsize < 72:
                raise MachOError("LC_SEGMENT_64 is shorter than segment_command_64")
            segment_name = _cstring(data[offset + 8 : offset + 24])
            nsects = struct.unpack_from("<I", data, offset + 64)[0]
            sections_end = 72 + nsects * 80
            if sections_end > cmdsize:
                raise MachOError("LC_SEGMENT_64 sections exceed cmdsize")
            entry["segment_name"] = segment_name
            entry["nsects"] = nsects
            if segment_name == "__TEXT":
                for section_index in range(nsects):
                    section_offset = offset + 72 + section_index * 80
                    section_segment = _cstring(data[section_offset + 16 : section_offset + 32])
                    section_fileoff = struct.unpack_from("<I", data, section_offset + 48)[0]
                    if section_segment == "__TEXT" and section_fileoff > 0:
                        if section_fileoff > len(data):
                            raise MachOError("__TEXT section fileoff extends past end of file")
                        text_section_fileoffs.append(section_fileoff)

        commands.append(entry)
        offset = command_end

    if offset != commands_end:
        raise MachOError("ncmds and sizeofcmds disagree")

    text_boundary = min(text_section_fileoffs) if text_section_fileoffs else None
    if text_boundary is not None and text_boundary < commands_end:
        raise MachOError("__TEXT section starts inside the load-command area")

    return {
        "magic": magic,
        "cputype": cputype,
        "cpusubtype": cpusubtype,
        "filetype": filetype,
        "ncmds": ncmds,
        "sizeofcmds": sizeofcmds,
        "flags": flags,
        "reserved": reserved,
        "file_size": len(data),
        "commands_end": commands_end,
        "text_section_boundary": text_boundary,
        "slack": text_boundary - commands_end if text_boundary is not None else None,
        "has_code_signature": any(command["cmd"] == LC_CODE_SIGNATURE for command in commands),
        "commands": commands,
    }


def public_info(info: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in info.items()
        if key != "commands"
    } | {
        "commands": [
            {key: value for key, value in command.items() if key != "raw"}
            for command in info["commands"]
        ]
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="path to a thin 64-bit Mach-O file")
    parser.add_argument("--require-arm64", action="store_true", help="fail unless cputype is arm64")
    args = parser.parse_args()

    try:
        info = parse_macho(args.binary.read_bytes())
        if args.require_arm64 and info["cputype"] != CPU_TYPE_ARM64:
            raise MachOError(f"expected arm64 cputype 0x{CPU_TYPE_ARM64:08x}, got 0x{info['cputype']:08x}")
    except (OSError, MachOError) as error:
        print(f"macho_info: {error}", file=sys.stderr)
        return 1

    print(json.dumps(public_info(info), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
