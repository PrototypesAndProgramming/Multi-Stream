"""Application entry point."""

from __future__ import annotations

import argparse
import logging
import sys
import traceback

from . import __version__
from .config import app_data_dir, load_settings
from .logutil import register_secret, setup_logging
from .winproc import IS_WINDOWS, find_ffmpeg, resource_dir

log = logging.getLogger("multistream")


def _run_selftest(report_path: str | None) -> int:
    from . import selftest

    out = open(report_path, "w", encoding="utf-8") if report_path else None

    def report(line: str) -> None:
        if sys.stdout is not None:
            try:
                print(line, flush=True)
            except OSError:
                pass
        if out:
            out.write(line + "\n")
            out.flush()

    try:
        return selftest.run(report)
    except Exception:
        report(traceback.format_exc())
        report("SELF TEST FAILED (crash)")
        return 2
    finally:
        if out:
            out.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="MultiStream", add_help=True)
    parser.add_argument("--selftest", action="store_true", help="run the end-to-end self test and exit")
    parser.add_argument("--report", help="write self-test output to this file")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    args, _unknown = parser.parse_known_args(argv)

    if args.version:
        if sys.stdout is not None:
            print(__version__)
        return 0

    setup_logging(app_data_dir() / "logs")
    log.info("MultiStream %s starting", __version__)

    if args.selftest:
        return _run_selftest(args.report)

    if IS_WINDOWS:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PrototypesAndProgramming.MultiStream")
        except Exception:
            pass

    from PySide6.QtCore import QLockFile
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .engine import Engine
    from .gui.main_window import MainWindow
    from .gui.theme import apply_theme

    app = QApplication(sys.argv[:1])
    app.setApplicationName("MultiStream")
    app.setOrganizationName("PrototypesAndProgramming")
    apply_theme(app)
    icon_path = resource_dir() / "assets" / "icon.png"
    icon = QIcon(str(icon_path)) if icon_path.exists() else None
    if icon:
        app.setWindowIcon(icon)

    def excepthook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log.error("Unexpected error:\n%s", text)
        try:
            QMessageBox.critical(None, "MultiStream error",
                                 f"Something went wrong:\n\n{exc}\n\nDetails are in the log folder:\n"
                                 f"{app_data_dir() / 'logs'}")
        except Exception:
            pass

    sys.excepthook = excepthook

    lock = QLockFile(str(app_data_dir() / "multistream.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(200):
        QMessageBox.information(None, "MultiStream", "MultiStream is already running.")
        return 0

    settings = load_settings()
    ffmpeg = find_ffmpeg(settings.ffmpeg_path)
    if not ffmpeg:
        QMessageBox.critical(None, "MultiStream",
                             "ffmpeg.exe was not found. Re-download MultiStream from the Releases page.")
        return 1
    log.info("Using ffmpeg: %s", ffmpeg)
    register_secret(settings.ingest_key)
    for d in settings.destinations:
        register_secret(d.key)

    engine = Engine(ffmpeg, settings.port, settings.ingest_key, settings.allow_lan, settings.relay_enabled)
    engine.start()
    engine.sync_destinations(settings.destinations)

    win = MainWindow(settings, engine, icon)
    win.show()
    load_error = getattr(settings, "_load_error", None)
    if load_error:
        QMessageBox.warning(win, "Settings reset", load_error)
    try:
        rc = app.exec()
    finally:
        log.info("Shutting down")
        engine.shutdown()
        lock.unlock()
    return rc
