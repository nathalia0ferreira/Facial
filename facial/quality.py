"""
quality.py — heurísticas simples de qualidade de captura, calculadas a
partir do frame (OpenCV) e do rosto detectado (bbox + pontos-chave do
InsightFace), sem nenhum modelo adicional.

Usado pela tela de Captura para: (1) alimentar o painel "Qualidade" em
tempo real, e (2) decidir quando uma captura é boa o suficiente para ser
adicionada automaticamente ao cadastro guiado.

São heurísticas de prototipagem, com limiares escolhidos "a olho" — não um
sistema de biometria calibrado. O objetivo é dar um feedback visual útil
sobre o que está atrapalhando a captura (luz, ângulo, distância), não
certificar qualidade forense. Assim como o limiar de similaridade em
matching.py, esses limiares merecem calibração com dados reais antes de
qualquer uso além deste protótipo.
"""

from typing import List, Optional, Tuple

import cv2
import numpy as np

Label = Tuple[str, Optional[float]]


def _brightness_label(gray: np.ndarray) -> Label:
    mean = float(gray.mean())
    if mean < 70 or mean > 215:
        return "Ruim", mean
    if mean < 100:
        return "Regular", mean
    return "Boa", mean


def _sharpness_label(gray: np.ndarray) -> Label:
    variance = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if variance < 40:
        return "Ruim", variance
    if variance < 80:
        return "Regular", variance
    return "Boa", variance


def _size_label(bbox: Tuple[int, int, int, int], frame_w: int, frame_h: int) -> Label:
    x1, y1, x2, y2 = bbox
    face_area = max(0, x2 - x1) * max(0, y2 - y1)
    frame_area = frame_w * frame_h
    ratio = face_area / frame_area if frame_area else 0.0
    if ratio < 0.05:
        return "Pequeno", ratio
    if ratio > 0.55:
        return "Grande", ratio
    return "Ideal", ratio


def _framing_label(bbox: Tuple[int, int, int, int], frame_w: int, frame_h: int) -> Label:
    x1, y1, x2, y2 = bbox
    cx = (x1 + x2) / 2
    cy = (y1 + y2) / 2
    offset_x = abs(cx - frame_w / 2) / (frame_w / 2) if frame_w else 0.0
    offset_y = abs(cy - frame_h / 2) / (frame_h / 2) if frame_h else 0.0
    offset = max(offset_x, offset_y)
    if offset > 0.35:
        return "Ajustar", offset
    return "OK", offset


def _angle_label(kps: Optional[List[Tuple[float, float]]]) -> Label:
    if not kps or len(kps) < 3:
        return "Indefinido", None
    left_eye, right_eye, nose = kps[0], kps[1], kps[2]
    eye_dx = right_eye[0] - left_eye[0]
    eye_dy = right_eye[1] - left_eye[1]
    tilt = abs(np.degrees(np.arctan2(eye_dy, eye_dx)))
    eyes_mid_x = (left_eye[0] + right_eye[0]) / 2
    eye_span = abs(eye_dx) or 1.0
    nose_offset_ratio = abs(nose[0] - eyes_mid_x) / eye_span
    score = max(tilt, nose_offset_ratio * 40)
    if tilt > 12 or nose_offset_ratio > 0.35:
        return "Lateral", score
    return "Frontal", score


def assess(frame: np.ndarray, bbox, kps) -> dict:
    """
    Retorna um dicionário com os rótulos exibidos no painel "Qualidade"
    (iluminacao/enquadramento/nitidez/tamanho/angulo, cada um como
    (rotulo, valor_numerico_ou_None)) e "aprovado" (bool) indicando se a
    captura atual está boa o suficiente para ser usada automaticamente
    no cadastro guiado. bbox/kps podem ser None quando nenhum rosto foi
    detectado no frame.
    """
    if bbox is None:
        vazio = ("-", None)
        return {
            "iluminacao": vazio,
            "enquadramento": vazio,
            "nitidez": vazio,
            "tamanho": vazio,
            "angulo": vazio,
            "aprovado": False,
        }

    h, w = frame.shape[:2]
    x1 = max(0, min(bbox[0], w))
    y1 = max(0, min(bbox[1], h))
    x2 = max(0, min(bbox[2], w))
    y2 = max(0, min(bbox[3], h))
    face_crop = frame[y1:y2, x1:x2]
    gray = cv2.cvtColor(face_crop if face_crop.size else frame, cv2.COLOR_BGR2GRAY)

    iluminacao = _brightness_label(gray)
    nitidez = _sharpness_label(gray)
    tamanho = _size_label(bbox, w, h)
    enquadramento = _framing_label(bbox, w, h)
    angulo = _angle_label(kps)

    aprovado = (
        iluminacao[0] == "Boa"
        and nitidez[0] in ("Boa", "Regular")
        and tamanho[0] == "Ideal"
        and enquadramento[0] == "OK"
        and angulo[0] == "Frontal"
    )

    return {
        "iluminacao": iluminacao,
        "enquadramento": enquadramento,
        "nitidez": nitidez,
        "tamanho": tamanho,
        "angulo": angulo,
        "aprovado": aprovado,
    }


def photo_problems(q: dict) -> List[str]:
    """
    Critérios de assess() que impedem cadastrar por foto. Mais tolerante que o
    cadastro pela webcam: numa foto pronta não dá para pedir que a pessoa se
    centralize ou se afaste, e isso não prejudica o reconhecimento.
    """
    reprovados = {
        "iluminacao": ("Ruim",),
        "nitidez": ("Ruim",),
        "tamanho": ("Pequeno",),
        "angulo": ("Lateral", "Indefinido"),
    }
    return [criterio for criterio, rotulos in reprovados.items() if q[criterio][0] in rotulos]
