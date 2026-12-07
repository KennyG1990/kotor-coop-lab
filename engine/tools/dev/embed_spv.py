#!/usr/bin/env python3
"""Embed compiled SPIR-V binaries into a C++ header as uint32_t arrays."""

import argparse
from pathlib import Path
import struct
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("inputs", nargs="+", help="Pairs of SymbolName=path.spv")
    args = parser.parse_args()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        "#pragma once",
        "// Auto-generated from SPIR-V binaries. Do not edit.",
        "#include <cstdint>",
        "#include <cstddef>",
        "",
        "namespace reone {",
        "namespace scene {",
        "",
    ]

    for spec in args.inputs:
        if "=" not in spec:
            print(f"embed_spv: invalid input '{spec}', expected NAME=PATH", file=sys.stderr)
            return 2
        name, spv_str = spec.split("=", 1)
        data = Path(spv_str).read_bytes()
        if len(data) == 0 or len(data) % 4 != 0:
            print(f"embed_spv: invalid SPIR-V byte length {len(data)} in {spv_str}", file=sys.stderr)
            return 1
        words = struct.unpack(f"<{len(data) // 4}I", data)
        lines.append(f"static const uint32_t {name}[] = {{")
        for i in range(0, len(words), 12):
            chunk = ", ".join(f"0x{w:08x}u" for w in words[i : i + 12])
            lines.append(f"    {chunk},")
        lines.append("};")
        lines.append(f"static constexpr size_t {name}Size = sizeof({name});")
        lines.append("")

    lines.extend([
        "} // namespace scene",
        "} // namespace reone",
        "",
    ])

    new_text = "\n".join(lines)
    if out_path.exists() and out_path.read_text(encoding="utf-8") == new_text:
        return 0
    out_path.write_text(new_text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
