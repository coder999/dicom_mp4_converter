"""Run: python test_dicom2mp4.py  (uses pydicom's public sample files)"""
import shutil
import tempfile
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from pydicom import dcmread
from pydicom.data import get_testdata_file

from dicom2mp4.cli import main
from dicom2mp4.converter import convert


def read_video(path):
    frames = imageio_ffmpeg.read_frames(str(path))
    w, h = next(frames)["size"]
    return np.array([np.frombuffer(f, np.uint8).reshape(h, w, 3) for f in frames])


def test_color_size_and_blackout(tmp):
    src = get_testdata_file("examples_ybr_color.dcm")  # JPEG color echo, 320x240
    convert(src, tmp / "a.mp4")
    video = read_video(tmp / "a.mp4")
    assert video.shape == (30, 240, 320, 3), video.shape
    r, g, b = video.reshape(-1, 3).mean(0)
    assert abs(g - r) < 10 and abs(g - b) < 10, ("green cast", r, g, b)

    plain = video[:, 100:160, 100:200]
    assert plain.max() > 50, "blackout check needs a bright area"
    convert(src, tmp / "b.mp4", blackout=[(90, 90, 120, 80)])
    assert read_video(tmp / "b.mp4")[:, 100:160, 100:200].max() < 10

    ds = dcmread(src)  # uncompressed, height not a multiple of 16
    ds.decompress()
    pixels = ds.pixel_array[:, :230].copy()
    ds.Rows, ds.PixelData = 230, pixels.tobytes()
    ds.save_as(tmp / "c.dcm")
    convert(tmp / "c.dcm", tmp / "c.mp4")
    assert read_video(tmp / "c.mp4").shape[1:3] == (230, 320)


def test_gray_window(tmp):
    src = get_testdata_file("emri_small.dcm")  # 10-frame grayscale
    ds = dcmread(src)
    ds.BitsAllocated = ds.BitsStored = 8
    ds.HighBit = 7
    ramp = np.tile(np.arange(64, dtype=np.uint8) * 4, (10, 64, 1))  # 0..252
    ds.PixelData = ramp.tobytes()
    ds.WindowCenter, ds.WindowWidth = 128, 256  # identity window
    ds.save_as(tmp / "w.dcm")
    convert(tmp / "w.dcm", tmp / "w.mp4")
    row = read_video(tmp / "w.mp4")[0, 32, :, 0].astype(int)
    assert abs(row[:-1] - ramp[0, 0, :-1]).max() <= 8, row  # kept, not stretched
    ds.NumberOfFrames = 1
    ds.PixelData = ramp[0].tobytes()
    (tmp / "in").mkdir()
    ds.save_as(tmp / "in" / "still.dcm")
    assert main([str(tmp / "in"), "-o", str(tmp / "out")]) == 0  # skipped, not failed


def test_crop(tmp):
    ds = dcmread(get_testdata_file("examples_ybr_color.dcm"))  # US, 320x240
    ds.decompress()
    frames = np.zeros((6, 240, 320, 3), np.uint8)
    frames[:, 5:20, 5:60] = 255  # static "scanner text": must be cropped off
    for i in range(6):
        frames[i, 100:150, 150 + i * 4:200 + i * 4] = 200  # moving "heart"
    ds.NumberOfFrames, ds.PixelData = 6, frames.tobytes()
    ds.PhotometricInterpretation = "RGB"
    ds.save_as(tmp / "us.dcm")
    convert(tmp / "us.dcm", tmp / "us.mp4", crop=True)
    video = read_video(tmp / "us.mp4")
    # moving area x 150..220, y 100..150, plus the 8 px margin
    assert video.shape[1:3] == (66, 86), video.shape
    assert video[:, :6, :6].max() < 40  # margin corner: empty, no text

    ds.Modality = "XA"  # X-ray is never cropped
    ds.save_as(tmp / "xa.dcm")
    convert(tmp / "xa.dcm", tmp / "xa.mp4", crop=True)
    assert read_video(tmp / "xa.mp4").shape[1:3] == (240, 320)


def test_folder_run(tmp):
    src = get_testdata_file("emri_small.dcm")
    names = ["A/IM_0001", "B/IM_0001", "C/1.2.840.1", "C/1.2.840.2", "D/x", "D/x.dcm"]
    for name in names:
        (tmp / "in" / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, tmp / "in" / name)
    (tmp / "in/notes.txt").write_text("not dicom")
    assert main([str(tmp / "in"), "-o", str(tmp / "out")]) == 0
    found = {p.relative_to(tmp / "out").as_posix() for p in (tmp / "out").rglob("*.mp4")}
    assert found == {"A/IM_0001.mp4", "B/IM_0001.mp4", "C/1.2.840.1.mp4",
                     "C/1.2.840.2.mp4", "D/x.mp4", "D/x.dcm.mp4"}, found


if __name__ == "__main__":
    for test in (test_color_size_and_blackout, test_gray_window, test_crop, test_folder_run):
        with tempfile.TemporaryDirectory() as d:
            test(Path(d))
        print("ok", test.__name__)
