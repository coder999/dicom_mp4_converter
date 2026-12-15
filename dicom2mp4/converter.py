"""
DICOM cine loop -> MP4 conversion.

Handles multi-frame ultrasound (echo) and XA/angio (cath) cine loops.
Covers the vendor variability that actually breaks naive pydicom->ffmpeg
pipelines: transfer syntax decoding, YBR color conversion, VOI/window
LUT application for high-bit-depth angio, and frame-rate resolution
across the several tags vendors use inconsistently.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import pydicom
from pydicom.pixels import apply_modality_lut, apply_voi_lut

logger = logging.getLogger(__name__)

DEFAULT_FALLBACK_FPS = 15.0


@dataclass
class ConversionResult:
    source: Path
    output: Path
    frame_count: int
    fps: float
    frame_shape: tuple[int, ...]
    warnings: list[str]


class DicomConversionError(RuntimeError):
    pass


class NotCineError(DicomConversionError):
    """A single still image (snapshot, report screen): skipped, not a failure."""


def _resolve_frame_rate(ds: pydicom.Dataset, warnings: list[str]) -> float:
    """
    Vendors populate different tags for cine frame rate, and not always
    correctly. Priority order, falling back sanely if all are missing
    or implausible.
    """
    candidates: list[tuple[str, float | None]] = [
        ("CineRate", getattr(ds, "CineRate", None)),
        ("RecommendedDisplayFrameRate", getattr(ds, "RecommendedDisplayFrameRate", None)),
    ]

    frame_time = getattr(ds, "FrameTime", None)
    if frame_time:
        try:
            candidates.append(("FrameTime", 1000.0 / float(frame_time)))
        except (ZeroDivisionError, ValueError):
            pass

    frame_time_vector = getattr(ds, "FrameTimeVector", None)
    if frame_time_vector:
        try:
            mean_ft = float(np.mean([float(t) for t in frame_time_vector if float(t) > 0]))
            candidates.append(("FrameTimeVector(mean)", 1000.0 / mean_ft))
        except (ZeroDivisionError, ValueError):
            pass

    for tag_name, value in candidates:
        if value is None:
            continue
        try:
            fps = float(value)
        except (TypeError, ValueError):
            continue
        # Sanity bound -- real cine loops don't run at 1fps or 200fps.
        # A tag holding a bogus value is more common than you'd hope.
        if 2.0 <= fps <= 120.0:
            return fps
        warnings.append(f"{tag_name}={fps:.1f} fps out of plausible range, skipped")

    warnings.append(f"No plausible frame rate tag found, defaulting to {DEFAULT_FALLBACK_FPS} fps")
    return DEFAULT_FALLBACK_FPS


def _to_uint8_frames(
    ds: pydicom.Dataset, warnings: list[str], auto_contrast: bool = False
) -> np.ndarray:
    """
    Normalize pixel_array to (n_frames, H, W, 3) uint8 RGB, regardless of
    source bit depth, photometric interpretation, or color space.
    """
    arr = ds.pixel_array

    if arr.ndim == 2:
        arr = arr[np.newaxis, ...]
    elif arr.ndim == 3 and getattr(ds, "SamplesPerPixel", 1) == 1:
        pass  # (frames, H, W) grayscale multi-frame
    elif arr.ndim == 3 and getattr(ds, "SamplesPerPixel", 1) == 3:
        arr = arr[np.newaxis, ...]  # single-frame color
    # else: (frames, H, W, 3) color multi-frame, already correct shape

    photometric = str(getattr(ds, "PhotometricInterpretation", "")).upper()

    # Color needs no conversion here: pydicom >= 3 pixel_array already returns
    # RGB for YBR sources. Converting again turns echo loops green.
    if getattr(ds, "SamplesPerPixel", 1) == 1:
        # Grayscale. By default show it the way the scanner's own viewer does,
        # using the window saved in the file; auto_contrast stretches it
        # instead, which looks punchier but also boosts noise on low-dose runs.
        arr = apply_modality_lut(arr, ds).astype(np.float32)
        center, width = ds.get("WindowCenter"), ds.get("WindowWidth")
        if auto_contrast:
            lo, hi = np.percentile(arr, [0.5, 99.5])
        elif center is not None and width is not None:
            if isinstance(center, pydicom.multival.MultiValue):
                center, width = center[0], width[0]
            lo = float(center) - float(width) / 2
            hi = float(center) + float(width) / 2
        elif "VOILUTSequence" in ds:
            arr = apply_voi_lut(arr, ds).astype(np.float32)
            lo, hi = float(arr.min()), float(arr.max())
        else:
            warnings.append("No window in file; contrast stretched automatically")
            lo, hi = np.percentile(arr, [0.5, 99.5])
        if hi <= lo:
            hi = lo + 1
        arr = (np.clip((arr - lo) / (hi - lo), 0, 1) * 255.0).round().astype(np.uint8)
        if photometric == "MONOCHROME1":
            arr = 255 - arr  # 0 = white; uncorrected it looks like a negative
        arr = np.stack([arr] * 3, axis=-1)  # gray -> RGB for the video encoder

    if arr.dtype != np.uint8:
        # Any remaining non-8-bit path (unusual color source data): rescale.
        arr = arr.astype(np.float32)
        arr -= arr.min()
        max_val = arr.max()
        if max_val > 0:
            arr = arr / max_val * 255.0
        arr = arr.astype(np.uint8)

    return arr


CROP_MARGIN = 8  # px kept around the moving area, so sector edges aren't clipped


def _motion_box(frames: np.ndarray) -> tuple[int, int, int, int] | None:
    """
    (x0, y0, x1, y1) around what moves in the loop: the heart moves, scanner
    text and scales don't. Rows/columns need >= 2% moving pixels, so a thin
    ECG trace or blinking cursor doesn't stretch the box. None if nothing moves.
    """
    moving = (frames.max(axis=0).astype(np.int16) - frames.min(axis=0)).max(axis=-1) > 24
    rows = np.flatnonzero(moving.mean(axis=1) > 0.02)
    cols = np.flatnonzero(moving.mean(axis=0) > 0.02)
    if rows.size == 0 or cols.size == 0:
        return None
    h, w = moving.shape
    x0, y0 = max(cols[0] - CROP_MARGIN, 0), max(rows[0] - CROP_MARGIN, 0)
    x1, y1 = min(cols[-1] + 1 + CROP_MARGIN, w), min(rows[-1] + 1 + CROP_MARGIN, h)
    # H.264 needs even sizes; trim rather than let the encoder rescale.
    return int(x0), int(y0), int(x1 - (x1 - x0) % 2), int(y1 - (y1 - y0) % 2)


def convert(
    dicom_path: str | Path,
    output_path: str | Path,
    *,
    fps_override: float | None = None,
    crf: int = 18,
    blackout: Sequence[tuple[int, int, int, int]] = (),
    auto_contrast: bool = False,
    crop: bool = False,
) -> ConversionResult:
    """
    Convert a single multi-frame DICOM cine loop to MP4.

    blackout: (x, y, width, height) pixel rectangles painted black in every
    frame, for burned-in patient text. Coordinates are in the uncropped image.

    crop: ultrasound only; trims to the moving image, dropping most scanner
    text. X-ray is left whole, since its still dark areas are still anatomy.

    Raises DicomConversionError on anything that prevents producing a
    usable video (missing pixel data, unsupported/undecodable transfer
    syntax, single-frame non-cine files).
    """
    dicom_path = Path(dicom_path)
    output_path = Path(output_path)
    warnings: list[str] = []

    try:
        ds = pydicom.dcmread(str(dicom_path))
    except Exception as exc:
        raise DicomConversionError(f"Could not read DICOM file: {exc}") from exc

    if "PixelData" not in ds:
        raise DicomConversionError("No PixelData in file")
    if int(ds.get("NumberOfFrames", 1) or 1) < 2:
        raise NotCineError("single image, not a cine loop")

    try:
        frames = _to_uint8_frames(ds, warnings, auto_contrast)
    except Exception as exc:
        # Almost always an undecodable transfer syntax -- missing
        # pylibjpeg/openjpeg/gdcm plugin for this file's compression.
        ts = getattr(ds, "file_meta", {}).get("TransferSyntaxUID", "unknown")
        raise DicomConversionError(
            f"Failed to decode pixel data (TransferSyntaxUID={ts}): {exc}"
        ) from exc

    if frames.shape[0] < 2:
        raise DicomConversionError(
            f"Only {frames.shape[0]} frame(s) found -- not a cine loop"
        )

    for x, y, w, h in blackout:
        # Fail rather than write a video with the text still showing.
        if x >= frames.shape[2] or y >= frames.shape[1]:
            raise DicomConversionError(
                f"Blackout {x},{y},{w},{h} is outside the "
                f"{frames.shape[2]}x{frames.shape[1]} image"
            )
        if not frames.flags.writeable:
            frames = frames.copy()
        frames[:, y:y + h, x:x + w] = 0

    if crop and str(ds.get("Modality", "")).upper() == "US":
        box = _motion_box(frames)
        if box is None:
            warnings.append("Nothing moves in this loop; not cropped")
        else:
            x0, y0, x1, y1 = box
            frames = frames[:, y0:y1, x0:x1]

    fps = fps_override or _resolve_frame_rate(ds, warnings)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    writer = imageio_ffmpeg.write_frames(
        str(output_path),
        (frames.shape[2], frames.shape[1]),
        fps=fps,
        codec="libx264",
        macro_block_size=2,  # default 16 stretches e.g. 800x600 to 800x608
        output_params=["-crf", str(crf)],
    )
    writer.send(None)
    try:
        for frame in frames:
            writer.send(np.ascontiguousarray(frame))
    finally:
        writer.close()

    for w in warnings:
        logger.warning("%s: %s", dicom_path.name, w)

    return ConversionResult(
        source=dicom_path,
        output=output_path,
        frame_count=frames.shape[0],
        fps=fps,
        frame_shape=frames.shape[1:],
        warnings=warnings,
    )
