"""What the speakers are playing right now, as 16 kHz mono sound: the other person's voice on a WhatsApp call.
WASAPI loopback, read through Windows' own audio interfaces (no extra program, no Stereo Mix). Nothing is recorded to disk."""
import ctypes
import queue
import threading
import time
from ctypes import POINTER, Structure, c_float, c_int, c_uint, c_uint16, c_uint32, c_ubyte, c_void_p, byref
from ctypes import wintypes

import numpy as np

import hands  # noqa: F401  (sets up the shared COM room)
from comtypes import CLSCTX_ALL, COMMETHOD, GUID, HRESULT, CoCreateInstance, IUnknown

SR = 16000
LOOPBACK = 0x00020000
SILENT = 0x2


class _Format(Structure):
    _fields_ = [("tag", c_uint16), ("channels", c_uint16), ("rate", c_uint32), ("bytes_s", c_uint32), ("align", c_uint16), ("bits", c_uint16), ("extra", c_uint16)]


class _Client(IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
    _methods_ = [COMMETHOD([], HRESULT, "Initialize", (["in"], c_int, "mode"), (["in"], wintypes.DWORD, "flags"), (["in"], ctypes.c_longlong, "dur"), (["in"], ctypes.c_longlong, "per"),
                           (["in"], c_void_p, "fmt"), (["in"], c_void_p, "session")),
                 COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint), "n")),
                 COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(ctypes.c_longlong), "t")),
                 COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint), "n")),
                 COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], c_int, "m"), (["in"], c_void_p, "f"), (["out"], POINTER(c_void_p), "c")),
                 COMMETHOD([], HRESULT, "GetMixFormat", (["out"], POINTER(c_void_p), "f")),
                 COMMETHOD([], HRESULT, "GetDevicePeriod", (["out"], POINTER(ctypes.c_longlong), "a"), (["out"], POINTER(ctypes.c_longlong), "b")),
                 COMMETHOD([], HRESULT, "Start"), COMMETHOD([], HRESULT, "Stop"), COMMETHOD([], HRESULT, "Reset"),
                 COMMETHOD([], HRESULT, "SetEventHandle", (["in"], c_void_p, "h")),
                 COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"), (["out"], POINTER(POINTER(IUnknown)), "o"))]


class _Capture(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
    _methods_ = [COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(c_void_p), "data"), (["out"], POINTER(c_uint), "frames"), (["out"], POINTER(c_uint), "flags"),
                           (["out"], POINTER(ctypes.c_ulonglong), "pos"), (["out"], POINTER(ctypes.c_ulonglong), "qpc")),
                 COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint, "frames")),
                 COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint), "n"))]


class _Device(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], wintypes.DWORD, "ctx"), (["in"], c_void_p, "p"), (["out"], POINTER(POINTER(IUnknown)), "o"))]


class _Devices(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "flow"), (["in"], wintypes.DWORD, "mask"), (["out"], POINTER(POINTER(IUnknown)), "c")),
                 COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "flow"), (["in"], c_int, "role"), (["out"], POINTER(POINTER(_Device)), "d"))]


def to_16k(x, rate, channels):
    """Interleaved float32 -> mono 16 kHz float32 (averaging down: good enough for speech)."""
    x = np.asarray(x, np.float32).reshape(-1, channels).mean(axis=1)
    if rate == SR:
        return x
    n = int(len(x) * SR / rate)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32) if n else np.zeros(0, np.float32)


class Loopback(threading.Thread):
    """Chunks of what is being played, in .q as int16 mono 16 kHz arrays, until close()."""

    def __init__(self, role=1):
        super().__init__(daemon=True)
        self.role, self.peak = role, 0  # 1 = the usual speakers, 2 = the "communications" device: calls often play there (a headset, say)
        self.q, self.stop, self.error, self.started = queue.Queue(maxsize=400), threading.Event(), None, threading.Event()
        self.start()
        self.started.wait(5)

    def close(self):
        self.stop.set()

    def run(self):
        try:
            with hands._com():
                dev = CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), _Devices, CLSCTX_ALL).GetDefaultAudioEndpoint(0, self.role)
                client = dev.Activate(byref(_Client._iid_), CLSCTX_ALL, None).QueryInterface(_Client)
                fmt = client.GetMixFormat()
                f = ctypes.cast(fmt, POINTER(_Format)).contents
                bits, ch, rate = f.bits, f.channels, f.rate
                if bits != 32:
                    raise RuntimeError("unexpected audio format")  # the shared mix is float32 on current Windows
                client.Initialize(0, LOOPBACK, 2_000_000, 0, fmt, None)
                cap = client.GetService(byref(_Capture._iid_)).QueryInterface(_Capture)
                client.Start()
                self.started.set()
                while not self.stop.is_set():
                    time.sleep(0.02)
                    while cap.GetNextPacketSize():
                        data, frames, flags, _p, _q = cap.GetBuffer()
                        if flags & SILENT or not data:
                            raw = np.zeros(frames * ch, np.float32)
                        else:
                            raw = np.ctypeslib.as_array(ctypes.cast(data, POINTER(c_float)), (frames * ch,)).copy()
                        cap.ReleaseBuffer(frames)
                        pcm = (np.clip(to_16k(raw, rate, ch), -1, 1) * 32767).astype(np.int16)
                        self.peak = max(self.peak, int(np.abs(pcm).max()) if len(pcm) else 0)
                        if not self.q.full():
                            self.q.put(pcm)
                client.Stop()
        except Exception as e:  # noqa: BLE001
            self.error = type(e).__name__ + ": " + str(e)[:120]
        finally:
            self.started.set()


class Both:
    """The speakers and the communications device together: whichever of them has the call's sound is heard. Same shape as a queue for call.py."""

    def __init__(self):
        self.a, self.b = Loopback(1), Loopback(2)
        self.error = self.a.error if self.a.error and self.b.error else None

    def get(self, timeout=0.1):
        got = []
        for lb in (self.a, self.b):
            try:
                got.append(lb.q.get_nowait())
            except queue.Empty:
                pass
        if not got:
            time.sleep(min(timeout, 0.02))
            raise queue.Empty
        return max(got, key=lambda x: int(np.abs(x).max()) if len(x) else 0)

    def peaks(self):
        return self.a.peak, self.b.peak

    def close(self):
        self.a.close()
        self.b.close()
