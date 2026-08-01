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
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import pydicom
from pydicom.pixel_data_handlers.util import apply_voi_lut, convert_color_space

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


def _to_uint8_frames(ds: pydicom.Dataset, warnings: list[str]) -> np.ndarray:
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

    if photometric.startswith("YBR"):
        arr = convert_color_space(arr, photometric, "RGB")
        warnings.append(f"Converted color space {photometric} -> RGB")

    elif getattr(ds, "SamplesPerPixel", 1) == 1:
        # Grayscale -- apply VOI/window LUT before bit-depth reduction.
        # Skipping this on 10/12-bit angio produces blown-out or flat frames.
        try:
            arr = apply_voi_lut(arr, ds)
        except Exception as exc:  # pydicom raises broadly here across versions
            warnings.append(f"VOI LUT not applied ({exc}); using raw pixel values")

        if photometric == "MONOCHROME1":
            # Inverted grayscale -- 0 = white. Left uncorrected this looks
            # like a photo negative.
            arr = arr.max() - arr

        arr = arr.astype(np.float32)
        lo, hi = np.percentile(arr, [0.5, 99.5])
        if hi <= lo:
            hi = arr.max() if arr.max() > lo else lo + 1
        arr = np.clip((arr - lo) / (hi - lo), 0, 1) * 255.0
        arr = arr.astype(np.uint8)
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


def convert(
    dicom_path: str | Path,
    output_path: str | Path,
    *,
    fps_override: float | None = None,
    crf: int = 18,
) -> ConversionResult:
    """
    Convert a single multi-frame DICOM cine loop to MP4.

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

    try:
        frames = _to_uint8_frames(ds, warnings)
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

    fps = fps_override or _resolve_frame_rate(ds, warnings)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    writer = imageio_ffmpeg.write_frames(
        str(output_path),
        (frames.shape[2], frames.shape[1]),
        fps=fps,
        codec="libx264",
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
