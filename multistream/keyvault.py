"""Protect stream keys at rest.

On Windows, keys are encrypted with DPAPI (CryptProtectData), which ties them
to the current Windows user account - the same mechanism browsers use for
saved passwords. Elsewhere (only used for development) they are stored
base64-encoded.
"""

from __future__ import annotations

import base64
import sys

_PREFIX_DPAPI = "dpapi:"
_PREFIX_PLAIN = "plain:"
_ENTROPY = b"MultiStream stream key v1"


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _CryptProtectData = _crypt32.CryptProtectData
    _CryptProtectData.argtypes = [ctypes.POINTER(_DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(_DATA_BLOB),
                                  ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DATA_BLOB)]
    _CryptProtectData.restype = wintypes.BOOL
    _CryptUnprotectData = _crypt32.CryptUnprotectData
    _CryptUnprotectData.argtypes = [ctypes.POINTER(_DATA_BLOB), ctypes.POINTER(wintypes.LPWSTR),
                                    ctypes.POINTER(_DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p,
                                    wintypes.DWORD, ctypes.POINTER(_DATA_BLOB)]
    _CryptUnprotectData.restype = wintypes.BOOL
    _LocalFree = _kernel32.LocalFree
    _LocalFree.argtypes = [ctypes.c_void_p]
    _LocalFree.restype = ctypes.c_void_p
    _CRYPTPROTECT_UI_FORBIDDEN = 0x01

    def _blob(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        return _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _protect(data: bytes) -> bytes:
        inp, _b1 = _blob(data)
        ent, _b2 = _blob(_ENTROPY)
        out = _DATA_BLOB()
        if not _CryptProtectData(ctypes.byref(inp), "MultiStream", ctypes.byref(ent), None, None,
                                 _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
            raise OSError(ctypes.get_last_error(), "CryptProtectData failed")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))

    def _unprotect(data: bytes) -> bytes:
        inp, _b1 = _blob(data)
        ent, _b2 = _blob(_ENTROPY)
        out = _DATA_BLOB()
        if not _CryptUnprotectData(ctypes.byref(inp), None, ctypes.byref(ent), None, None,
                                   _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
            raise OSError(ctypes.get_last_error(), "CryptUnprotectData failed")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
else:
    _protect = None
    _unprotect = None


def protect(secret: str) -> str:
    if not secret:
        return ""
    raw = secret.encode("utf-8")
    if _protect is not None:
        try:
            return _PREFIX_DPAPI + base64.b64encode(_protect(raw)).decode("ascii")
        except OSError:
            pass
    return _PREFIX_PLAIN + base64.b64encode(raw).decode("ascii")


def unprotect(stored: str) -> str:
    """Decode a stored secret. Returns "" if it can't be decoded (e.g. the
    config was copied from another Windows user)."""
    if not stored:
        return ""
    try:
        if stored.startswith(_PREFIX_DPAPI):
            if _unprotect is None:
                return ""
            return _unprotect(base64.b64decode(stored[len(_PREFIX_DPAPI):])).decode("utf-8")
        if stored.startswith(_PREFIX_PLAIN):
            return base64.b64decode(stored[len(_PREFIX_PLAIN):]).decode("utf-8")
    except (OSError, ValueError, UnicodeDecodeError):
        return ""
    return stored  # legacy / hand-edited plain value
