"""Build a clean, end-user ready Windows release ZIP archive."""
from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

INCLUDE_FILES = [
    "main.py",
    "requirements.txt",
    "README.md",
    "LICENSE",
    "config/settings.json",
    "config/calibration.json",
    "一键安装依赖.bat",
    "一键全自动刷分身.bat",
    "一键后台静默刷分身.bat",
    "一键停止刷分身.bat",
    "一键校准模板.bat",
]

INCLUDE_GLOBS = [
    ("morimens_autofarm", "*.py"),
    ("config/templates", "*.png"),
]


def build_release_zip(version: str, out_dir: Path = Path("dist")) -> Path:
    root = Path.cwd()
    out_dir.mkdir(parents=True, exist_ok=True)
    archive_stem = f"morimens-boss-autofarm-{version}"
    zip_path = out_dir / f"{archive_stem}.zip"

    files_to_pack: list[Path] = []
    for rel in INCLUDE_FILES:
        p = root / rel
        if not p.exists():
            raise FileNotFoundError(f"Missing required release file: {rel}")
        files_to_pack.append(p)

    for folder, pattern in INCLUDE_GLOBS:
        for p in sorted((root / folder).glob(pattern)):
            # Exclude any personal team-specific support_1..4 portraits if present locally
            if folder == "config/templates" and p.stem.startswith("support_") and p.stem[8:].isdigit():
                continue
            files_to_pack.append(p)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in files_to_pack:
            rel = p.relative_to(root).as_posix()
            zf.write(p, arcname=f"{archive_stem}/{rel}")

    return zip_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Pack clean release ZIP for morimens-boss-autofarm")
    parser.add_argument("--version", default="v1.0.0", help="Release tag/version, e.g. v1.0.0")
    parser.add_argument("--out-dir", type=Path, default=Path("dist"))
    args = parser.parse_args()
    out = build_release_zip(args.version, args.out_dir)
    print(f"Created release archive: {out} ({out.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
