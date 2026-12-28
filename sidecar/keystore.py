#!/usr/bin/env python3
"""Save one DeepSeek API key with Windows DPAPI (current-user encryption)."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
from pathlib import Path


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _blob(data: bytes):
    if not data:
        return _DataBlob(0, None), None
    buf = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _crypt32():
    if not hasattr(ctypes, "windll"):
        raise OSError("Windows DPAPI is not available on this platform")
    return ctypes.windll.crypt32


def _local_free(pointer) -> None:
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.LocalFree(pointer)


def protect(text: str) -> bytes:
    """Encrypt a UTF-8 string for the current Windows user."""
    crypt32 = _crypt32()
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob), wintypes.LPCWSTR, ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    in_blob, in_buf = _blob(text.encode("utf-8"))
    out_blob = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), "查帐每一笔 API Key", None, None, None,
        0x01,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(out_blob),
    )
    del in_buf
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _local_free(out_blob.pbData)


def unprotect(blob: bytes) -> str:
    """Decrypt bytes previously returned by protect()."""
    crypt32 = _crypt32()
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    in_blob, in_buf = _blob(blob)
    out_blob = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None,
        0x01, ctypes.byref(out_blob),
    )
    del in_buf
    if not ok:
        raise ctypes.WinError()
    try:
        raw = ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _local_free(out_blob.pbData)
    return raw.decode("utf-8")


class KeyStore:
    """A single DPAPI-protected key file, with no plaintext fallback."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> str:
        try:
            raw = base64.b64decode(self.path.read_bytes(), validate=True)
            return unprotect(raw).strip()
        except (OSError, ValueError):
            return ""

    def save(self, key: str) -> None:
        key = key.strip()
        if not key:
            raise ValueError("empty API key")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(self.path.suffix + ".tmp")
        temp.write_bytes(base64.b64encode(protect(key)))
        temp.replace(self.path)

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
