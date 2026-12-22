"""
dpapi.py — criptografa bytes com a DPAPI do Windows (CryptProtectData).

Usado para guardar os embeddings faciais (dado biométrico sensível, LGPD
art. 11) cifrados em disco. A chave é gerenciada pelo próprio Windows e
amarrada à conta do usuário: não há arquivo de chave para vazar ou ir parar
no GitHub. Consequência: o banco só abre na mesma conta, no mesmo PC.

Sem dependências: só ctypes da biblioteca padrão.
"""

import ctypes
import sys
from ctypes import wintypes

AVAILABLE = sys.platform == "win32"

_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _call(data: bytes, protect: bool) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DataBlob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = fn(
        ctypes.byref(blob_in), None, None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def protect(data: bytes) -> bytes:
    return _call(data, protect=True)


def unprotect(data: bytes) -> bytes:
    return _call(data, protect=False)
