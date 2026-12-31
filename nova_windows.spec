# Windows onedir build. Console streams are required by the worker protocol.
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

workers = [
    "nova_overlay", "nova_audio", "nova_system_audio", "nova_session",
    "nova_llm", "nova_practice", "nova_productivity", "nova_dictation",
    "nova_notes", "nova_vision", "nova_feast", "nova_feast_dialog", "nova_share_dialog", "nova_share", "nova_speech", "nova_remote", "nova_mini", "nova_playback", "nova_audio_archive", "nova_cloud_voice", "nova_cloud_voice_dialog", "nova_windows", "nova_network",
    "faster_whisper", "ctranslate2", "tokenizers", "onnxruntime",
]
a = Analysis(
    ["nova_launcher.py"],
    pathex=["."],
    binaries=collect_dynamic_libs("ctranslate2"),
    datas=collect_data_files("faster_whisper") + [("installer/llm.ico", "installer")],
    hiddenimports=workers,
    excludes=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel", "PySide6.QtPdf"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="LLM", icon="installer/llm.ico",
          debug=False, strip=False, upx=False, console=False,
          contents_directory=".")
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="NOVA")
