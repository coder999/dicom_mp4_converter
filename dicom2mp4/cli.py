"""
CLI entry point. Supports a single file or a directory (recursed for
.dcm files, or files with no extension -- common for exported cath/echo
studies that don't retain a suffix).
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .converter import DicomConversionError, convert

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def _is_probably_dicom(path: Path) -> bool:
    if path.suffix.lower() in (".dcm", ".dicom", ".ima"):
        return True
    if path.suffix == "":
        try:
            with open(path, "rb") as f:
                f.seek(128)
                return f.read(4) == b"DICM"
        except OSError:
            return False
    return False


def _collect_inputs(input_path: Path) -> list[Path]:
    if input_path.is_file():
        return [input_path]
    return sorted(p for p in input_path.rglob("*") if p.is_file() and _is_probably_dicom(p))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Convert DICOM cine loops (cath/echo multi-frame) to MP4."
    )
    parser.add_argument("input", help="DICOM file or directory to convert")
    parser.add_argument(
        "-o", "--output",
        help="Output file (single input) or directory (batch input). "
             "Defaults to alongside source with .mp4 extension.",
    )
    parser.add_argument("--fps", type=float, default=None, help="Override detected frame rate")
    parser.add_argument("--crf", type=int, default=18, help="H.264 quality, lower = better (default 18)")
    parser.add_argument("--strict-dedup", action="store_true",
                         help="Skip files where output already exists instead of overwriting")
    args = parser.parse_args(argv)

    input_path = Path(args.input)
    if not input_path.exists():
        logger.error("Input path does not exist: %s", input_path)
        return 1

    files = _collect_inputs(input_path)
    if not files:
        logger.error("No DICOM files found at %s", input_path)
        return 1

    is_batch = len(files) > 1 or input_path.is_dir()
    output_dir = Path(args.output) if (args.output and is_batch) else None
    single_output = Path(args.output) if (args.output and not is_batch) else None

    succeeded, failed = 0, 0
    for f in files:
        if single_output:
            out = single_output
        elif output_dir:
            out = output_dir / f.with_suffix(".mp4").name
        else:
            out = f.with_suffix(".mp4")

        if args.strict_dedup and out.exists():
            logger.info("Skipping (exists): %s", out)
            continue

        try:
            result = convert(f, out, fps_override=args.fps, crf=args.crf)
            logger.info(
                "OK: %s -> %s (%d frames @ %.1f fps)",
                f.name, out.name, result.frame_count, result.fps,
            )
            succeeded += 1
        except DicomConversionError as exc:
            logger.error("FAILED: %s (%s)", f.name, exc)
            failed += 1

    logger.info("Done: %d succeeded, %d failed", succeeded, failed)
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
