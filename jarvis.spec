# PyInstaller recipe for Jarvis.exe. Build with:  .\build.ps1
# Packages that load files or code at run time are collected whole (collect_all). Never also
# exclude one of them: excludes win over hidden imports (matplotlib makes the documents charts).
# Plugins are plain files loaded at run time, so all Jarvis modules they may import are included,
# and every module a plugin's files import is added by name (PyInstaller can't see those imports).
# Package metadata is copied too: Pipecat and others read their own version at startup.
import ast
from pathlib import Path

from core.build import stamp
from plugins.growth.manifest import write as review_manifest
from plugins.growth.night import pack as pack_source
from plugins.updates.changes import pack
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

datas = [("ui/web", "ui/web"), ("ui/jarvis.ico", "ui"), ("plugins", "plugins")]
datas += [(str(app), "phone") for app in Path("phone").glob("Jarvis-*.apk")]  # the Android app (scripts/phone_app.py)
binaries = []
hiddenimports = [
    "pipecat.services.whisper.stt",
    "voice.parakeet",
    "pipecat.services.moonshine.stt",
    "pipecat.services.deepgram.stt",
    "pipecat.services.piper.tts",
    "pipecat.services.kokoro.tts",
    "pipecat.services.anthropic.llm",
    "pipecat.services.openai.llm",
    "pipecat.transports.local.audio",
    "pipecat.audio.vad.silero",
    "pipecat.audio.turn.smart_turn.local_smart_turn_v3",
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pystray._win32",
    "keyring.backends.Windows",
    "pycaw.pycaw",
    "PIL.ImageGrab",
    "winsound",
    "aiohttp",
]
for package in ["webview", "faster_whisper", "ctranslate2", "onnxruntime", "piper", "piper_tts",
                "moonshine_voice", "onnx_asr", "tokenizers", "clr_loader", "pythonnet",
                "comtypes", "pycaw", "pipecat_resampler", "kokoro_onnx", "supertonic", "espeakng_loader",
                "phonemizer", "winrt", "googleapiclient", "google_auth_oauthlib", "google.auth",
                "google.oauth2", "httplib2", "oauthlib", "requests_oauthlib", "pypdf", "livekit",
                "aiortc", "aioice", "pylibsrtp", "playwright", "fpdf", "docx", "openpyxl", "pptx", "matplotlib", "edge_tts", "av", "certifi", "psutil", "tzdata"]:
    package_datas, package_binaries, package_imports = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_imports
for jarvis_package in ["core", "brain", "voice", "ui"]:
    hiddenimports += collect_submodules(jarvis_package)
for plugin_file in Path("plugins").glob("*/*.py"):
    for node in ast.walk(ast.parse(plugin_file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            hiddenimports += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            hiddenimports.append(node.module)
datas += collect_data_files("pipecat")
datas.append((str(stamp(Path("build") / "stamp")), "."))
datas.append((str(pack(Path("build") / "stamp")), "."))  # what changed in each version, from git
datas.append((str(review_manifest(Path("build") / "stamp")), "."))  # what the checks found in this source (Growth)
datas.append((str(pack_source(Path("build") / "stamp", Path("."))), "."))  # Jarvis's own source, for Growth's night shift
for distribution in ["pipecat-ai", "jarvis", "piper-tts", "pywebview", "pycaw",
                     "onnx-asr", "kokoro-onnx", "supertonic", "google-api-python-client", "google-auth"]:
    datas += copy_metadata(distribution, recursive=True)

analysis = Analysis(
    ["jarvis.pyw"],
    pathex=["."],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "IPython", "scipy"],  # scipy: only scripts/voice_search.py uses it
)
# Google's package carries the description of all 600 of its services (110 MB). Jarvis uses three.
# Taken out here, because PyInstaller's own recipe for that package adds them too.
GOOGLE_SERVICES = {"calendar.v3.json", "drive.v3.json", "gmail.v1.json"}
analysis.datas = [entry for entry in analysis.datas
                  if "discovery_cache" not in entry[0] or not entry[0].endswith(".json") or Path(entry[0]).name in GOOGLE_SERVICES]
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    exclude_binaries=True,
    name="Jarvis",
    icon="ui/jarvis.ico",
    console=False,
)
coll = COLLECT(exe, analysis.binaries, analysis.datas, name="Jarvis")
