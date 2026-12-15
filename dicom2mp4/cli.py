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

from .converter import DicomConversionError, NotCineError, convert

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


DICOM_SUFFIXES = (".dcm", ".dicom", ".ima")


def _is_probably_dicom(path: Path) -> bool:
    if path.name.upper() == "DICOMDIR":  # disc index, holds no images
        return False
    if path.suffix.lower() in DICOM_SUFFIXES:
        return True
    # Check content, not the name: UID names like 1.2.840.113 look like they
    # have a suffix.
    try:
        with open(path, "rb") as f:
            f.seek(128)
            return f.read(4) == b"DICM"
    except OSError:
        return False


def _output_name(path: Path) -> str:
    # with_suffix() would cut the last part off a UID name.
    stem = path.stem if path.suffix.lower() in DICOM_SUFFIXES else path.name
    return stem + ".mp4"


def _rectangle(text: str) -> tuple[int, int, int, int]:
    try:
        x, y, w, h = (int(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("expected X,Y,WIDTH,HEIGHT in pixels") from None
    if x < 0 or y < 0 or w <= 0 or h <= 0:
        raise argparse.ArgumentTypeError("X,Y must be >= 0 and WIDTH,HEIGHT > 0")
    return x, y, w, h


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
    parser.add_argument("--blackout", type=_rectangle, action="append", default=[],
                        metavar="X,Y,W,H",
                        help="Paint a rectangle black in every frame, to hide burned-in "
                             "patient text. Pixels from top left; repeatable.")
    parser.add_argument("--crop", action="store_true",
                        help="Ultrasound only: crop to the moving image, dropping most "
                             "scanner text around it")
    parser.add_argument("--auto-contrast", action="store_true",
                        help="Stretch grayscale contrast instead of using the window "
                             "saved in the file (punchier, but noisier)")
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

    succeeded, failed, skipped = 0, 0, 0
    used: set[Path] = set()
    for f in files:
        if single_output:
            out = single_output
        elif output_dir:
            out = output_dir / f.relative_to(input_path).with_name(_output_name(f))
        else:
            out = f.with_name(_output_name(f))
        if out in used:  # e.g. IM1 and IM1.dcm side by side
            out = out.with_name(f.name + ".mp4")
        used.add(out)

        if args.strict_dedup and out.exists():
            logger.info("Skipping (exists): %s", out)
            continue

        try:
            result = convert(f, out, fps_override=args.fps, crf=args.crf,
                             blackout=args.blackout,
                             auto_contrast=args.auto_contrast,
                             crop=args.crop)
            logger.info(
                "OK: %s -> %s (%d frames @ %.1f fps)",
                f.name, out.name, result.frame_count, result.fps,
            )
            succeeded += 1
        except NotCineError as exc:
            logger.info("Skipped: %s (%s)", f.name, exc)
            skipped += 1
        except DicomConversionError as exc:
            logger.error("FAILED: %s (%s)", f.name, exc)
            failed += 1

    logger.info("Done: %d converted, %d skipped, %d failed", succeeded, skipped, failed)
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
