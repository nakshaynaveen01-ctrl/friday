"""Which programs are making sound right now, read from Windows itself: the proof that something is really playing."""
import ctypes
import os
import time
from ctypes import POINTER, c_float, c_int, c_uint, c_void_p, c_wchar_p
from ctypes import wintypes

import hands  # noqa: F401  (sets up the shared COM room before comtypes is used)
from comtypes import CLSCTX_ALL, COMMETHOD, GUID, HRESULT, CoCreateInstance, IUnknown


class _Meter(IUnknown):
    _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
    _methods_ = [COMMETHOD([], HRESULT, "GetPeakValue", (["out"], POINTER(c_float), "peak"))]


class _Session(IUnknown):  # IAudioSessionControl2; only the first and the process id are used, the rest keep the order right
    _iid_ = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
    _methods_ = [COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(c_int), "state")),
                 *(COMMETHOD([], HRESULT, n) for n in ("a", "b", "c", "d", "e", "f", "g", "h", "i", "j")),
                 COMMETHOD([], HRESULT, "GetProcessId", (["out"], POINTER(wintypes.DWORD), "pid"))]


class _List(IUnknown):
    _iid_ = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}")
    _methods_ = [COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_int), "n")),
                 COMMETHOD([], HRESULT, "GetSession", (["in"], c_int, "i"), (["out"], POINTER(POINTER(IUnknown)), "s"))]


class _Manager(IUnknown):
    _iid_ = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
    _methods_ = [COMMETHOD([], HRESULT, "a"), COMMETHOD([], HRESULT, "b"),
                 COMMETHOD([], HRESULT, "GetSessionEnumerator", (["out"], POINTER(POINTER(_List)), "l"))]


class _Device(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], wintypes.DWORD, "ctx"), (["in"], c_void_p, "p"),
                           (["out"], POINTER(POINTER(IUnknown)), "o"))]


class _Devices(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "flow"), (["in"], wintypes.DWORD, "mask"), (["out"], POINTER(POINTER(IUnknown)), "c")),
                 COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "flow"), (["in"], c_int, "role"), (["out"], POINTER(POINTER(_Device)), "d"))]


def _exe(pid):
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    buf, n = ctypes.create_unicode_buffer(520), wintypes.DWORD(520)
    ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
    ctypes.windll.kernel32.CloseHandle(h)
    return os.path.basename(buf.value).lower()


def heard(secs=0.6):
    """{program: how loud} for everything audible in the next moment, without Friday's own voice. None if Windows can't say."""
    try:
        hands._com()
        dev = CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), _Devices, CLSCTX_ALL).GetDefaultAudioEndpoint(0, 1)
        found = dev.Activate(ctypes.byref(_Manager._iid_), CLSCTX_ALL, None).QueryInterface(_Manager).GetSessionEnumerator()
        meters = []
        for i in range(found.GetCount()):
            s = found.GetSession(i)
            pid = s.QueryInterface(_Session).GetProcessId()
            if pid and pid != os.getpid():
                meters.append((_exe(pid), s.QueryInterface(_Meter)))
        out, end = {}, time.time() + secs
        while True:
            for exe, m in meters:
                out[exe] = max(out.get(exe, 0.0), m.GetPeakValue())
            if time.time() > end:
                return {k: round(v, 4) for k, v in out.items() if v > 0.0005 and not k.startswith("python")}
            time.sleep(0.03)
    except Exception:
        return None


class _Volume(IUnknown):  # ISimpleAudioVolume
    _iid_ = GUID("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")
    _methods_ = [COMMETHOD([], HRESULT, "SetMasterVolume", (["in"], c_float, "v"), (["in"], c_void_p, "ctx")),
                 COMMETHOD([], HRESULT, "GetMasterVolume", (["out"], POINTER(c_float), "v")),
                 COMMETHOD([], HRESULT, "SetMute", (["in"], c_int, "m"), (["in"], c_void_p, "ctx")),
                 COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(c_int), "m"))]


def restore_own_volume():
    """Friday's own sound, back to full. Windows turns an app down (even to 0) while a call is on the speakers ("reduce other sounds"), and can leave it there.
    Only Friday's own python sessions are touched, never another app's. Returns how many were turned up."""
    fixed = 0
    try:
        hands._com()
        dev = CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), _Devices, CLSCTX_ALL).GetDefaultAudioEndpoint(0, 1)
        found = dev.Activate(ctypes.byref(_Manager._iid_), CLSCTX_ALL, None).QueryInterface(_Manager).GetSessionEnumerator()
        for i in range(found.GetCount()):
            s = found.GetSession(i)
            pid = s.QueryInterface(_Session).GetProcessId()
            if pid and _exe(pid).startswith("python"):
                v = s.QueryInterface(_Volume)
                if v.GetMute() or v.GetMasterVolume() < 0.99:
                    v.SetMute(0, None)
                    v.SetMasterVolume(1.0, None)
                    fixed += 1
    except Exception:
        return 0
    return fixed
