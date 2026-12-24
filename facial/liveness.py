"""
liveness.py — prova de vida por desafio: a pessoa precisa virar o rosto para
um lado sorteado antes de ter o acesso autorizado.

Numa foto (papel ou celular), virar ou aproximar a imagem encolhe olhos e nariz
juntos, então o nariz continua no meio dos olhos. Num rosto de verdade, ele se
desloca. Não protege contra vídeo que mostre o movimento pedido, nem contra
máscara: para isso é preciso um modelo próprio.
"""

import random
import time
from typing import List, Optional, Tuple

import numpy as np

from facial.matching import DEFAULT_THRESHOLD, same_person

FRONTAL_MAX = 0.20  # desvio máximo do nariz para começar o desafio
TURN_MIN = 0.25  # deslocamento exigido (1.0 = distância entre os olhos); foto girada chegou a 0.19 nos testes
MAX_TILT = 0.27  # inclinação dos olhos (~15 graus); acima disso a medida não é confiável
CHALLENGE_SECONDS = 8.0
VERIFIED_SECONDS = 5.0  # validade da prova depois da última vez em que a pessoa foi vista


def nose_offset(kps: Optional[List[Tuple[float, float]]]) -> Optional[float]:
    """Deslocamento do nariz em relação ao meio dos olhos; positivo = direita
    da imagem. None se não der para medir."""
    if not kps or len(kps) < 3:
        return None
    (lx, ly), (rx, ry), (nx, ny) = kps[:3]
    dx, dy = rx - lx, ry - ly
    if dx <= 0 or abs(dy) > MAX_TILT * dx:
        return None
    return float(((nx - (lx + rx) / 2) * dx + (ny - (ly + ry) / 2) * dy) / (dx * dx + dy * dy))


class LivenessCheck:
    """Acompanha o desafio de quem está na frente da webcam."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.name: Optional[str] = None
        self.side: Optional[str] = None  # "direita" ou "esquerda" da tela
        self._start_offset = 0.0
        self._start_embedding: Optional[np.ndarray] = None
        self._deadline = 0.0
        self._verified_until = 0.0

    def update(
        self, name: Optional[str], embedding: np.ndarray, kps,
        threshold: float = DEFAULT_THRESHOLD, now: Optional[float] = None,
    ) -> str:
        """
        Processa um frame e retorna "aprovado", "pendente", "expirado" (fim do
        prazo sem o movimento) ou "desconhecido". `name` é quem o rosto do
        frame parece ser, ou None.
        """
        now = time.monotonic() if now is None else now
        if name and self.name and name != self.name:
            self.reset()

        if self._verified_until:
            if name and now <= self._verified_until:
                self._verified_until = now + VERIFIED_SECONDS
                return "aprovado"
            if name or now > self._verified_until:
                self.reset()
            if not name:
                return "desconhecido"

        offset = nose_offset(kps)
        if self.side:
            if now > self._deadline:
                self.reset()
                return "expirado"
            moved = 0.0 if offset is None else offset - self._start_offset
            if self.side == "esquerda":
                moved = -moved
            # Mesmo rosto do início: impede mostrar a foto de alguém e depois
            # virar o próprio rosto.
            if moved >= TURN_MIN and same_person([self._start_embedding, embedding], threshold):
                self.side = None
                self._verified_until = now + VERIFIED_SECONDS
                return "aprovado"
            return "pendente"

        if not name:
            return "desconhecido"
        self.name = name
        if offset is not None and abs(offset) <= FRONTAL_MAX:
            self.side = random.choice(("direita", "esquerda"))
            self._start_offset = offset
            self._start_embedding = embedding
            self._deadline = now + CHALLENGE_SECONDS
        return "pendente"
