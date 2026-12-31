"""Dispatch desktop and worker entry points in the frozen Windows build."""
import runpy
import sys
import os
import io


def restore_worker_streams():
    """Connect windowed workers to the pipes supplied by QProcess on Windows."""
    if sys.platform != "win32":
        return
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.argtypes = [wintypes.DWORD]
    kernel.GetStdHandle.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.DuplicateHandle.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE,
                                      ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD,
                                      wintypes.BOOL, wintypes.DWORD]
    process = kernel.GetCurrentProcess()
    for name, number, mode, flags in (("stdin", -10, "r", os.O_RDONLY),
                                      ("stdout", -11, "w", os.O_WRONLY),
                                      ("stderr", -12, "w", os.O_WRONLY)):
        if getattr(sys, name) is not None:
            continue
        handle = kernel.GetStdHandle(number & 0xffffffff)
        duplicate = wintypes.HANDLE()
        try:
            if not handle or not kernel.DuplicateHandle(process, handle, process,
                    ctypes.byref(duplicate), 0, False, 2):
                raise OSError("No inherited stream")
            fd = msvcrt.open_osfhandle(duplicate.value, flags | os.O_BINARY)
            stream = io.TextIOWrapper(os.fdopen(fd, mode + "b", buffering=0),
                                      encoding="utf-8", errors="replace", line_buffering=True,
                                      write_through=True)
        except OSError:
            stream = open(os.devnull, mode, encoding="utf-8")
        setattr(sys, name, stream)
        setattr(sys, "__" + name + "__", stream)

WORKERS = {
    "nova_audio", "nova_system_audio", "nova_session", "nova_llm",
    "nova_practice", "nova_productivity", "nova_dictation", "nova_notes", "nova_vision", "nova_feast", "nova_playback",
}


def configure_desktop_diagnostics():
    """Keep windowed-app failures available even without a console."""
    if not getattr(sys, "frozen", False):
        return
    import faulthandler
    import threading
    import traceback
    from nova_paths import DATA_DIR

    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        log = open(DATA_DIR / "desktop-errors.log", "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    sys._nova_diagnostic_log = log
    faulthandler.enable(file=log, all_threads=True)
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, log)
            setattr(sys, "__" + name + "__", log)

    def report(exc_type, value, tb):
        traceback.print_exception(exc_type, value, tb, file=log)
        log.flush()

    sys.excepthook = report
    threading.excepthook = lambda args: report(args.exc_type, args.exc_value, args.exc_traceback)


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker":
        restore_worker_streams()
    else:
        configure_desktop_diagnostics()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker":
        name = sys.argv[2]
        if name not in WORKERS:
            raise SystemExit("Unknown worker")
        sys.argv = [name, *sys.argv[3:]]
        runpy.run_module(name, run_name="__main__", alter_sys=True)
    else:
        runpy.run_module("nova_overlay", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
