"""
barra_titulo.py — pinta a barra de título NATIVA do Windows com as cores do
app (static/style.css), em vez de trocar por uma barra desenhada em HTML.

A barra nativa mantém tudo o que o Windows faz sozinho (arrastar, encaixar
nas bordas, duplo clique para maximizar, redimensionar); só a cor muda.
Usa a API DWM do Windows 11. No Windows 10 só o modo escuro é aplicado e as
cores exatas são ignoradas, sem erro.
"""

import ctypes
import os
from ctypes import wintypes

# Atributos de DwmSetWindowAttribute
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36


def _colorref(hex_color: str) -> int:
    """'#rrggbb' -> COLORREF (0x00bbggrr), formato que a DWM espera."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return (b << 16) | (g << 8) | r


def _find_own_window(title: str) -> int:
    """HWND da janela deste processo com o título dado. Filtra pelo PID para
    não pegar outra janela com o mesmo nome (ex.: uma pasta aberta)."""
    user32 = ctypes.windll.user32
    pid = os.getpid()
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == title:
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(callback, 0)
    return found[0] if found else 0


def aplicar_tema(title: str, fundo: str, texto: str, borda: str) -> bool:
    """Aplica as cores à barra de título. Retorna False se a janela não foi
    achada; a barra fica no padrão do Windows, sem afetar o resto do app."""
    hwnd = _find_own_window(title)
    if not hwnd:
        return False
    dwm = ctypes.windll.dwmapi
    attrs = [
        (_DWMWA_USE_IMMERSIVE_DARK_MODE, 1),  # ícones de minimizar/fechar claros
        (_DWMWA_CAPTION_COLOR, _colorref(fundo)),
        (_DWMWA_TEXT_COLOR, _colorref(texto)),
        (_DWMWA_BORDER_COLOR, _colorref(borda)),
    ]
    for attr, value in attrs:
        val = ctypes.c_int(value)
        # Retorno ignorado de propósito: Windows 10 recusa as cores (só aceita
        # o modo escuro) e isso não deve impedir a janela de abrir.
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(val), ctypes.sizeof(val))
    return True


assert _colorref("#0d1526") == 0x0026150D  # autoteste da conversão de cor
