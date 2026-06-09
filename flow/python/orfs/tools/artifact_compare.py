# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class FileComparison:
    name: str
    status: str
    left_exists: bool
    right_exists: bool
    left_size: int | None
    right_size: int | None
    left_sha256: str
    right_sha256: str


@dataclass(frozen=True)
class DirectoryComparison:
    left: str
    right: str
    total: int
    same: int
    different: int
    missing: int
    first_difference: str
    files: list[FileComparison]


def compare_dirs(left: str | Path, right: str | Path, *, normalize_spef_date: bool = False) -> DirectoryComparison:
    left_dir = Path(left)
    right_dir = Path(right)
    names = sorted(
        {path.name for path in left_dir.iterdir() if path.is_file()}
        | {path.name for path in right_dir.iterdir() if path.is_file()}
    )
    rows: list[FileComparison] = []
    same = 0
    different = 0
    missing = 0
    first_difference = ""
    for name in names:
        left_path = left_dir / name
        right_path = right_dir / name
        left_exists = left_path.exists()
        right_exists = right_path.exists()
        if not left_exists or not right_exists:
            status = "missing"
            missing += 1
            if not first_difference:
                first_difference = name
            rows.append(
                FileComparison(
                    name=name,
                    status=status,
                    left_exists=left_exists,
                    right_exists=right_exists,
                    left_size=left_path.stat().st_size if left_exists else None,
                    right_size=right_path.stat().st_size if right_exists else None,
                    left_sha256="",
                    right_sha256="",
                )
            )
            continue
        left_sha = _sha256(left_path, normalize_spef_date=normalize_spef_date)
        right_sha = _sha256(right_path, normalize_spef_date=normalize_spef_date)
        status = "same" if left_sha == right_sha else "different"
        if status == "same":
            same += 1
        else:
            different += 1
            if not first_difference:
                first_difference = name
        rows.append(
            FileComparison(
                name=name,
                status=status,
                left_exists=True,
                right_exists=True,
                left_size=left_path.stat().st_size,
                right_size=right_path.stat().st_size,
                left_sha256=left_sha,
                right_sha256=right_sha,
            )
        )
    return DirectoryComparison(
        left=str(left_dir),
        right=str(right_dir),
        total=len(rows),
        same=same,
        different=different,
        missing=missing,
        first_difference=first_difference,
        files=rows,
    )


def _sha256(path: Path, *, normalize_spef_date: bool) -> str:
    digest = hashlib.sha256()
    if normalize_spef_date and path.suffix.lower() == ".spef":
        for line in path.read_bytes().splitlines(keepends=True):
            if line.lstrip().startswith(b"*DATE "):
                continue
            digest.update(line)
    else:
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare two flat ORFS artifact directories by filename and SHA256.")
    parser.add_argument("left", help="Left artifact directory, for example results/.../tcl_runner")
    parser.add_argument("right", help="Right artifact directory, for example results/.../python_runner")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--normalize-spef-date",
        action="store_true",
        help="Ignore SPEF *DATE header lines when hashing .spef files.",
    )
    parser.add_argument("--fail-on-diff", action="store_true", help="Return nonzero if any file differs or is missing.")
    args = parser.parse_args(argv)

    result = compare_dirs(args.left, args.right, normalize_spef_date=args.normalize_spef_date)
    if args.json:
        print(json.dumps(asdict(result), indent=2, sort_keys=True))
    else:
        _print_result(result)
    if args.fail_on_diff and (result.different or result.missing):
        return 1
    return 0


def _print_result(result: DirectoryComparison) -> None:
    print(f"left:  {result.left}")
    print(f"right: {result.right}")
    print(
        f"total={result.total} same={result.same} "
        f"different={result.different} missing={result.missing}"
    )
    if result.first_difference:
        print(f"first_difference={result.first_difference}")
    for item in result.files:
        if item.status == "same":
            continue
        left_sha = item.left_sha256[:16] if item.left_sha256 else "-"
        right_sha = item.right_sha256[:16] if item.right_sha256 else "-"
        print(
            f"{item.status:9} {item.name} "
            f"left_size={item.left_size} right_size={item.right_size} "
            f"left_sha={left_sha} right_sha={right_sha}"
        )


if __name__ == "__main__":
    raise SystemExit(main())
