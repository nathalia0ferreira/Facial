"""
main.py — ponto de entrada da versão web do protótipo (HTML/CSS/JS rodando
dentro de uma janela desktop, via pywebview) — substitui a interface antiga
em Tkinter (app.py, movido para .paraexcluir/ por não ser mais usado).

A lógica de reconhecimento facial (detecção, embedding, comparação por
similaridade de cosseno) não muda — continua em face_engine.py, matching.py
e quality.py. Só a interface trocou de Tkinter para HTML/CSS/JS.

Rodar com: python main.py
"""

import os

import webview

from facial.api import Api
from facial.janela import (
    aplicar_tema,
    centralizar,
    liberar_camera_local,
    ocultar_titulo_e_icone,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.path.join(BASE_DIR, "static", "index.html")

# Em algumas máquinas Windows, janelas frameless colidem com um bug conhecido
# do backend WinForms do pywebview (recursão infinita ao processar
# window.native.AccessibilityObject, geralmente disparado por ferramentas de
# acessibilidade/UI Automation do Windows inspecionando a janela). Se isso
# acontecer mesmo com pywebview atualizado (requirements.txt pede >=5.3.2,
# versão que já corrige esse bug em boa parte dos casos), troque FRAMELESS
# para False abaixo: a barra de título própria (HTML/CSS) some e a barra
# nativa do Windows volta, sem afetar nada da lógica de reconhecimento.
FRAMELESS = False

WINDOW_TITLE = "Reconhecimento Facial"


def main() -> None:
    api = Api()
    api.frameless = FRAMELESS
    # frameless=True remove a barra de título padrão do Windows; a barra de
    # título própria (mesmo tema escuro do resto do app) fica em
    # static/index.html/app.js, arrastável pela classe "pywebview-drag-region".
    # easy_drag=False é necessário para que só essa área arraste a janela —
    # caso contrário a janela inteira viraria uma "alça" e nada mais clicaria.
    window = webview.create_window(
        WINDOW_TITLE,
        INDEX_PATH,
        js_api=api,
        width=1360,
        height=860,
        min_size=(1000, 600),  # menor tamanho em que o layout ainda cabe sem cortar
        background_color="#0b1220",
        frameless=FRAMELESS,
        easy_drag=False if FRAMELESS else True,
    )
    api._window = window
    window.events.shown += lambda: centralizar(WINDOW_TITLE)
    if not FRAMELESS:
        # Barra nativa com as cores do app (--sidebar-bg, --text-muted e
        # --border de static/style.css), mantendo o comportamento do Windows.
        window.events.shown += lambda: aplicar_tema(
            WINDOW_TITLE, fundo="#0b1220", texto="#8b96a8", borda="#0b1220"
        )
        window.events.shown += lambda: ocultar_titulo_e_icone(WINDOW_TITLE)
    liberar_camera_local()
    # debug abre o DevTools automaticamente; fica desligado no uso normal.
    # Para depurar a interface: $env:FACIAL_DEBUG = "1" antes de rodar.
    webview.start(debug=os.environ.get("FACIAL_DEBUG") == "1")


if __name__ == "__main__":
    main()
