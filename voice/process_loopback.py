"""Windows' recorder for the sound of one program ("process loopback"), used by voice/app_audio.py.

Windows only offers this to programs written in C, so the first half of this file repeats the
parts of Windows' own definitions that are needed (audioclient.h, mmdeviceapi.h); open_loopback()
is the only function. Windows only: import it inside the function that uses it.
"""
# ruff: noqa: RUF012  (comtypes wants plain lists on the classes)
import ctypes
import threading
from ctypes import HRESULT, POINTER, byref, c_void_p, wintypes

from comtypes import COMMETHOD, GUID, COMObject, IUnknown

from voice.app_audio import RATE, START_WAIT_SECS, AudioError

LOOPBACK_DEVICE = "VAD\\Process_Loopback"
PROCESS_LOOPBACK, WITH_ITS_CHILDREN = 1, 0
VT_BLOB = 65
SHARED = 0
LOOPBACK, EVENT_CALLBACK, CONVERT, GOOD_CONVERSION = 0x00020000, 0x00040000, 0x80000000, 0x08000000
WAVE_FORMAT_PCM = 1


class LoopbackParams(ctypes.Structure):
    _fields_ = [("activation", ctypes.c_int), ("process_id", wintypes.DWORD), ("mode", ctypes.c_int)]


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.ULONG), ("data", c_void_p)]


class PropVariant(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3), ("blob", Blob)]


class WaveFormat(ctypes.Structure):
    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [("tag", wintypes.WORD), ("channels", wintypes.WORD), ("rate", wintypes.DWORD),
                ("bytes_per_sec", wintypes.DWORD), ("block", wintypes.WORD),
                ("bits", wintypes.WORD), ("extra", wintypes.WORD)]


class ActivateOperation(IUnknown):
    _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
    _methods_ = [COMMETHOD([], HRESULT, "GetActivateResult",
                           (["out"], POINTER(HRESULT), "result"),
                           (["out"], POINTER(POINTER(IUnknown)), "interface"))]


class ActivateHandler(IUnknown):
    _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
    _methods_ = [COMMETHOD([], HRESULT, "ActivateCompleted",
                           (["in"], POINTER(ActivateOperation), "operation"))]


class AgileObject(IUnknown):
    """Says that Windows may call the handler from any thread."""
    _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
    _methods_ = []


class Activated(COMObject):
    _com_interfaces_ = [ActivateHandler, AgileObject]

    def __init__(self):
        super().__init__()
        self.ready = threading.Event()

    def ActivateCompleted(self, operation):
        self.ready.set()
        return 0


class CaptureClient(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(c_void_p), "data"),
                  (["out"], POINTER(wintypes.UINT), "frames"), (["out"], POINTER(wintypes.DWORD), "flags"),
                  (["in"], c_void_p, "position"), (["in"], c_void_p, "counter")),
        COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], wintypes.UINT, "frames")),
        COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(wintypes.UINT), "frames"))]


class AudioClient(IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Initialize", (["in"], ctypes.c_int, "mode"), (["in"], wintypes.DWORD, "flags"),
                  (["in"], ctypes.c_longlong, "buffer"), (["in"], ctypes.c_longlong, "period"),
                  (["in"], POINTER(WaveFormat), "format"), (["in"], c_void_p, "session")),
        COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(wintypes.UINT), "frames")),
        COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(ctypes.c_longlong), "latency")),
        COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(wintypes.UINT), "frames")),
        COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], ctypes.c_int, "mode"),
                  (["in"], c_void_p, "format"), (["in"], c_void_p, "closest")),
        COMMETHOD([], HRESULT, "GetMixFormat", (["in"], c_void_p, "format")),
        COMMETHOD([], HRESULT, "GetDevicePeriod", (["in"], c_void_p, "normal"), (["in"], c_void_p, "least")),
        COMMETHOD([], HRESULT, "Start"),
        COMMETHOD([], HRESULT, "Stop"),
        COMMETHOD([], HRESULT, "Reset"),
        COMMETHOD([], HRESULT, "SetEventHandle", (["in"], wintypes.HANDLE, "event")),
        COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"),
                  (["out"], POINTER(POINTER(IUnknown)), "service"))]


def open_loopback(process_id: int) -> AudioClient:
    """Windows' recorder for what this program plays, as 16 kHz mono."""
    params = LoopbackParams(PROCESS_LOOPBACK, process_id, WITH_ITS_CHILDREN)
    wanted = PropVariant(kind=VT_BLOB, blob=Blob(ctypes.sizeof(params), ctypes.cast(byref(params), c_void_p)))
    handler = Activated()
    operation = POINTER(ActivateOperation)()
    activate = ctypes.windll.mmdevapi.ActivateAudioInterfaceAsync
    activate.argtypes = [wintypes.LPCWSTR, POINTER(GUID), c_void_p, c_void_p, c_void_p]
    activate.restype = HRESULT
    activate(LOOPBACK_DEVICE, byref(AudioClient._iid_), byref(wanted),
             handler.QueryInterface(ActivateHandler), byref(operation))
    if not handler.ready.wait(START_WAIT_SECS):
        raise AudioError("Windows didn't let me listen to the app's sound.")
    result, client = operation.GetActivateResult()
    if result:
        raise AudioError(f"Windows didn't let me listen to the app's sound ({result & 0xFFFFFFFF:#x}).")
    client = client.QueryInterface(AudioClient)
    sound = WaveFormat(WAVE_FORMAT_PCM, 1, RATE, RATE * 2, 2, 16, 0)
    client.Initialize(SHARED, LOOPBACK | EVENT_CALLBACK | CONVERT | GOOD_CONVERSION, 0, 0, byref(sound), None)
    return client
