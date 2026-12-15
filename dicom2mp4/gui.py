"""
Drag-and-drop window: drop DICOM files or folders, get MP4s.

A folder X is written to a new folder X-mp4 beside it; a single file to an
.mp4 beside it. Runs the same code as the command line (cli.main).
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, scrolledtext

from tkinterdnd2 import DND_FILES, TkinterDnD

from .cli import main as cli_main


def _output_for(path: Path) -> Path:
    if path.is_dir():
        return path.with_name(path.name + "-mp4")
    return path.with_suffix(".mp4") if path.suffix else path.with_name(path.name + ".mp4")


_DONE = object()


class _QueueHandler(logging.Handler):
    def __init__(self, q: queue.Queue[str]):
        super().__init__()
        self.q = q

    def emit(self, record: logging.LogRecord) -> None:
        self.q.put(self.format(record))


class App:
    def __init__(self, root: TkinterDnD.Tk):
        self.root = root
        self.log_q: queue.Queue = queue.Queue()
        self.busy = False
        root.title("DICOM to MP4")
        root.geometry("720x480")

        self.drop = tk.Label(
            root, text="Drop DICOM files or folders here", relief="groove",
            height=5, font=("Segoe UI", 14), bg="#eef3f8",
        )
        self.drop.pack(fill="x", padx=12, pady=(12, 6))
        self.drop.drop_target_register(DND_FILES)
        self.drop.dnd_bind("<<Drop>>", self._on_drop)

        row = tk.Frame(root)
        row.pack(fill="x", padx=12)
        tk.Button(row, text="Choose folder...", command=self._choose).pack(side="left")
        self.crop = tk.BooleanVar(value=True)
        tk.Checkbutton(row, text="Crop echo to the image", variable=self.crop).pack(side="left", padx=12)
        self.auto = tk.BooleanVar(value=False)
        tk.Checkbutton(row, text="Auto contrast (cath)", variable=self.auto).pack(side="left")

        self.log = scrolledtext.ScrolledText(root, height=16, state="disabled", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, padx=12, pady=12)
        self._say("Output: a dropped folder X goes to a new folder X-mp4 beside it.")

        handler = _QueueHandler(self.log_q)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(logging.INFO)
        root.after(100, self._drain)

    def _say(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _drain(self) -> None:
        while not self.log_q.empty():
            line = self.log_q.get_nowait()
            if line is _DONE:
                self.busy = False
                self.drop.configure(text="Drop DICOM files or folders here")
            else:
                self._say(line)
        self.root.after(100, self._drain)

    def _on_drop(self, event) -> str:
        self.start([Path(p) for p in self.root.tk.splitlist(event.data)])
        return event.action

    def _choose(self) -> None:
        folder = filedialog.askdirectory()
        if folder:
            self.start([Path(folder)])

    def start(self, paths: list[Path]) -> None:
        if self.busy:
            self._say("Still working on the last drop; try again when it says Done.")
            return
        self.busy = True
        self.drop.configure(text="Converting...")
        flags = (["--crop"] if self.crop.get() else []) + (["--auto-contrast"] if self.auto.get() else [])
        threading.Thread(target=self._run, args=(paths, flags), daemon=True).start()

    def _run(self, paths: list[Path], flags: list[str]) -> None:
        try:
            for p in paths:
                out = _output_for(p)
                self.log_q.put(f"\n{p}  ->  {out}")
                cli_main([str(p), "-o", str(out), *flags])
        except Exception as exc:  # show it rather than die silently in a windowed exe
            self.log_q.put(f"ERROR: {exc!r}")
        finally:
            self.log_q.put(_DONE)  # Tk is not thread-safe: the UI thread resets itself


def main(argv: list[str] | None = None) -> int:
    root = TkinterDnD.Tk()
    app = App(root)
    paths = [Path(a) for a in (sys.argv[1:] if argv is None else argv)]
    if paths:  # files dropped onto the .exe icon
        root.after(200, lambda: app.start(paths))
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
