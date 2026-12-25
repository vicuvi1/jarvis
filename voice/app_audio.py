"""The sound of a call that runs in another app (WhatsApp, Viber).

    the app's own sound  -> AppSound -> Jarvis hears the other side, and nothing else on the PC
    Jarvis's voice -> "CABLE Input" ==(VB-CABLE)==> "CABLE Output" -> the app's microphone

AppSound uses Windows' process loopback: it records what one program (and the programs it started)
plays, before it reaches the speakers. A virtual cable (VB-CABLE, free) carries Jarvis's voice the
other way: what is played into one end comes out of the other as a microphone. AppMicrophone tells
Windows that this one app should use that microphone, the same choice as in Settings > System >
Sound > Volume mixer. The user's own default microphone is never changed.

Everything here blocks for a moment, so call it from a thread.
"""
import ctypes
import json
import threading
import time
from ctypes import POINTER, byref, c_void_p, wintypes
from pathlib import Path

import psutil
import pyaudio
from loguru import logger

from core.paths import DATA_DIR

RATE = 16000
BLOCK_MS = 20
START_WAIT_SECS = 5
CABLE_PLAYS_INTO = "cable input"
CABLE_COMES_OUT = "cable output"

SILENT = 2
CAPTURE_DEVICES, ACTIVE = 1, 1
ROLES = (0, 1, 2)  # Windows' default, multimedia and communications device


class AudioError(Exception):
    """Why the call's sound can't work, in words for the user."""


# Hearing one app


class AppSound:
    """Gives on_audio(16 kHz mono 16-bit bytes) 20 ms at a time, from its own thread.

    Windows sends nothing while the app is quiet, so silence is filled in by the clock: speech
    detection needs to hear the pause after a sentence."""

    def __init__(self, process_id: int, on_audio):
        self.process_id = process_id
        self.on_audio = on_audio
        self.stopping = threading.Event()
        self.started = threading.Event()
        self.problem: Exception | None = None
        self.thread = threading.Thread(target=self.run, name="app sound", daemon=True)

    def start(self):
        self.thread.start()
        if not self.started.wait(START_WAIT_SECS * 2) and not self.problem:
            self.problem = AudioError("Windows didn't let me listen to the app's sound.")
        if self.problem:
            self.stopping.set()
            if isinstance(self.problem, AudioError):
                raise self.problem
            raise AudioError("Windows didn't let me listen to the app's sound.") from self.problem

    def stop(self):
        self.stopping.set()
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=2)

    def run(self):
        import comtypes

        from voice.process_loopback import CaptureClient, open_loopback

        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        event = ctypes.windll.kernel32.CreateEventW(None, False, False, None)
        client = None
        try:
            client = open_loopback(self.process_id)
            client.SetEventHandle(event)
            capture = client.GetService(byref(CaptureClient._iid_)).QueryInterface(CaptureClient)
            client.Start()
            self.started.set()
            self.listen(capture, event)
        except Exception as error:  # noqa: BLE001 (Windows' COM errors; start() tells it)
            if self.started.is_set() and not self.stopping.is_set():
                logger.warning(f"The app's sound stopped: {error}")
            self.problem = error
            self.started.set()
        finally:
            if client:
                try:
                    client.Stop()
                except comtypes.COMError:
                    pass
            ctypes.windll.kernel32.CloseHandle(event)

    def listen(self, capture, event):
        block = RATE * 2 * BLOCK_MS // 1000
        heard = bytearray()
        given = 0
        began = time.monotonic()
        while not self.stopping.is_set():
            ctypes.windll.kernel32.WaitForSingleObject(event, BLOCK_MS)
            while capture.GetNextPacketSize():
                data, frames, flags = capture.GetBuffer(None, None)
                heard += bytes(frames * 2) if flags & SILENT else ctypes.string_at(data, frames * 2)
                capture.ReleaseBuffer(frames)
            due = int((time.monotonic() - began) * 1000 / BLOCK_MS) * block
            while len(heard) >= block:
                self.on_audio(bytes(heard[:block]))
                del heard[:block]
                given += block
            behind = due - given - len(heard)
            if behind > 5 * block:  # 100 ms without a sound: the app is quiet
                self.on_audio(bytes(heard) + bytes(block - len(heard)))
                heard.clear()
                given += block


# The virtual cable


def cable_speaker() -> int | None:
    """PyAudio's number for the end of the cable Jarvis speaks into, or None without VB-CABLE."""
    audio = pyaudio.PyAudio()
    try:
        host_api = audio.get_default_host_api_info()["index"]
        for index in range(audio.get_device_count()):
            info = audio.get_device_info_by_index(index)
            if (info["hostApi"] == host_api and info["maxOutputChannels"] > 0
                    and info["name"].lower().startswith(CABLE_PLAYS_INTO)):
                return index
        return None
    finally:
        audio.terminate()


def cable_microphone():
    """The other end of the cable, as Windows' device, or None."""
    import comtypes
    from pycaw.pycaw import AudioUtilities

    comtypes.CoInitialize()
    enumerator = AudioUtilities.GetDeviceEnumerator()
    devices = enumerator.EnumAudioEndpoints(CAPTURE_DEVICES, ACTIVE)
    for number in range(devices.GetCount()):
        device = AudioUtilities.CreateDevice(devices.Item(number))
        if device and (device.FriendlyName or "").lower().startswith(CABLE_COMES_OUT):
            return device
    return None


def family(process_id: int) -> set[int]:
    """The program and every program it started."""
    try:
        process = psutil.Process(process_id)
        return {process_id} | {child.pid for child in process.children(recursive=True)}
    except psutil.Error:
        return {process_id}


def listens_to_cable(process_id: int) -> bool:
    """Whether the app really has the cable open as its microphone right now."""
    import comtypes
    from pycaw.api.audiopolicy import IAudioSessionControl2, IAudioSessionManager2

    comtypes.CoInitialize()
    microphone = cable_microphone()
    if not microphone:
        return False
    manager = microphone._dev.Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None)
    sessions = manager.QueryInterface(IAudioSessionManager2).GetSessionEnumerator()
    ours = family(process_id)
    for number in range(sessions.GetCount()):
        session = sessions.GetSession(number).QueryInterface(IAudioSessionControl2)
        if session.GetState() == ACTIVE and session.GetProcessId() in ours:
            return True
    return False


# Which microphone one app uses


CAPTURE = 1
CAPTURE_INTERFACE = "{2eef81be-33fa-4800-9670-1cd474972c3f}"
POLICY_CLASS = "Windows.Media.Internal.AudioPolicyConfig"
POLICY_IIDS = ("{ab3d4648-e242-459f-b02f-541c70306324}",  # Windows 11 and 10 21H2
               "{2a59116d-6c4f-45e0-a74f-707e3fef9258}")  # Windows 10 before that
SET_FOR_APP, GET_FOR_APP = 25, 26  # places in the interface's list of functions
NOT_KNOWN_YET = -2147024809  # Windows' "wrong parameter": this program has never used sound


class AppMicrophone:
    """Gives one app the cable as its microphone, and later its own choice back.

    Windows remembers the choice for good, so what the app had before is also written to a file:
    if Jarvis closes in the middle of a call, the next start puts it back (put_back_leftover)."""

    def __init__(self, process_id: int, file: Path = DATA_DIR / "call_microphone.json"):
        self.process_id = process_id
        self.file = file

    def use_cable(self) -> bool:
        """False when Windows doesn't know the app's sound yet (it has never played or recorded
        anything): try again once it rings."""
        microphone = cable_microphone()
        if not microphone:
            raise AudioError(NO_CABLE)
        wanted = f"\\\\?\\SWD#MMDEVAPI#{microphone.id}#{CAPTURE_INTERFACE}"
        done = False
        for process_id in family(self.process_id):
            try:
                before = [get_microphone(process_id, role) for role in ROLES]
            except OSError as error:
                if error.winerror != NOT_KNOWN_YET:
                    raise
                continue
            if any(device != wanted for device in before):
                self.remember(program_of(process_id), [d if d != wanted else "" for d in before])
                for role in ROLES:
                    set_microphone(process_id, role, wanted)
            done = True
        return done

    def remember(self, program: str, before: list[str]):
        saved = read_saved(self.file)
        if program and program not in saved:
            saved[program] = before
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(saved), encoding="utf-8")

    def put_back(self):
        put_back_leftover(self.file)


def read_saved(file: Path) -> dict[str, list[str]]:
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def put_back_leftover(file: Path = DATA_DIR / "call_microphone.json"):
    """Every app in the file gets the microphone it had before. One that isn't running keeps its
    line in the file, for the next time."""
    saved = read_saved(file)
    if not saved:
        return
    for process in psutil.process_iter(["exe"]):
        before = saved.get(process.info["exe"] or "")
        if not before:
            continue
        try:
            for role, device in zip(ROLES, before, strict=True):
                set_microphone(process.pid, role, device)
        except OSError:
            continue  # this one never used sound; another process of the same program did
        saved[process.info["exe"]] = []
    left = {program: before for program, before in saved.items() if before}
    if left:
        file.write_text(json.dumps(left), encoding="utf-8")
    else:
        file.unlink(missing_ok=True)


def program_of(process_id: int) -> str:
    try:
        return psutil.Process(process_id).exe()
    except psutil.Error:
        return ""


def get_microphone(process_id: int, role: int) -> str:
    """The microphone Windows gives this app, "" when it follows the default."""
    name = c_void_p()
    call_policy(GET_FOR_APP, POINTER(c_void_p), process_id, role, byref(name))
    return text_of(name)


def set_microphone(process_id: int, role: int, device: str):
    name = windows_text(device) if device else c_void_p()
    try:
        call_policy(SET_FOR_APP, c_void_p, process_id, role, name)
    finally:
        free_text(name)


def call_policy(place: int, kind, process_id: int, role: int, value):
    policy = audio_policy()
    try:
        table = ctypes.cast(ctypes.cast(policy, POINTER(c_void_p))[0], POINTER(c_void_p))
        function = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, wintypes.UINT, ctypes.c_int, ctypes.c_int, kind)
        function(table[place])(policy, process_id, CAPTURE, role, value)
    finally:
        release(policy)


NO_CABLE = ("Calls in WhatsApp and Viber need the free VB-CABLE, which carries my voice into the app. "
            "Install it from vb-audio.com/Cable and restart the PC.")


def runtime():
    library = ctypes.windll.combase
    library.WindowsCreateString.argtypes = [wintypes.LPCWSTR, wintypes.UINT, POINTER(c_void_p)]
    library.WindowsCreateString.restype = ctypes.HRESULT
    library.WindowsDeleteString.argtypes = [c_void_p]
    library.WindowsGetStringRawBuffer.argtypes = [c_void_p, c_void_p]
    library.WindowsGetStringRawBuffer.restype = wintypes.LPCWSTR
    library.RoGetActivationFactory.argtypes = [c_void_p, c_void_p, POINTER(c_void_p)]
    library.RoGetActivationFactory.restype = ctypes.c_long
    return library


def windows_text(text: str) -> c_void_p:
    made = c_void_p()
    runtime().WindowsCreateString(text, len(text), byref(made))
    return made


def text_of(made: c_void_p) -> str:
    if not made:
        return ""
    text = runtime().WindowsGetStringRawBuffer(made, None) or ""
    free_text(made)
    return text


def free_text(made: c_void_p):
    if made:
        runtime().WindowsDeleteString(made)


def audio_policy() -> c_void_p:
    """The part of Windows behind the "Volume mixer" page's choice of devices per app."""
    import comtypes

    comtypes.CoInitialize()
    name = windows_text(POLICY_CLASS)
    try:
        for iid in POLICY_IIDS:
            policy = c_void_p()
            if runtime().RoGetActivationFactory(name, byref(comtypes.GUID(iid)), byref(policy)) == 0 and policy:
                return policy
    finally:
        free_text(name)
    raise AudioError("This version of Windows doesn't let me choose the app's microphone.")


def release(policy: c_void_p):
    table = ctypes.cast(ctypes.cast(policy, POINTER(c_void_p))[0], POINTER(c_void_p))
    ctypes.WINFUNCTYPE(wintypes.ULONG, c_void_p)(table[2])(policy)
