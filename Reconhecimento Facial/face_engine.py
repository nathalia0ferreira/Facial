"""
face_engine.py — wrapper fino sobre o InsightFace (referência ArcFace).

Isola o carregamento do modelo e a extração de embedding num único lugar,
para que enroll.py, recognize.py e api.py não precisem repetir essa lógica.

Modelo padrão: "buffalo_sc" — pack leve do InsightFace, adequado a CPU
(sem GPU), coerente com os requisitos de hardware da seção 7 da
proposta (PCs de academia, sem GPU dedicada).
Para maior acurácia em máquinas mais robustas, pode-se trocar para
"buffalo_l" via o parâmetro --model (nos scripts de linha de comando).
"""

from typing import List, Optional, Tuple

import numpy as np


class FaceEngine:
    def __init__(self, model_name: str = "buffalo_sc", det_size: int = 320):
        # Import feito aqui dentro (e não no topo do arquivo) para que
        # scripts que só usam a lógica de matching (matching.py) não
        # precisem ter insightface instalado para rodar seus testes.
        from insightface.app import FaceAnalysis

        self.app = FaceAnalysis(
            name=model_name,
            providers=["CPUExecutionProvider"],
        )
        # ctx_id=-1 força CPU explicitamente (sem tentar GPU/CUDA)
        self.app.prepare(ctx_id=-1, det_size=(det_size, det_size))

    def analyze(self, bgr_image: np.ndarray) -> Tuple[
        Optional[np.ndarray],
        Optional[Tuple[int, int, int, int]],
        Optional[List[Tuple[float, float]]],
        int,
    ]:
        """
        Detecta todos os rostos numa imagem (formato BGR, padrão OpenCV) e
        retorna (embedding, bbox, kps, quantidade_de_rostos):
        - embedding: vetor do maior rosto encontrado, ou None se nenhum rosto
        - bbox: (x1, y1, x2, y2) do maior rosto, ou None
        - kps: 5 pontos-chave do rosto (olho esquerdo, olho direito, nariz,
          canto da boca esquerdo, canto da boca direito), na ordem que o
          InsightFace retorna, ou None se indisponível — usados para
          desenhar os pontos faciais na prévia e estimar se o rosto está
          frontal (quality.py)
        - quantidade_de_rostos: total de rostos detectados na imagem (0 se
          nenhum) — útil para diagnóstico (mais de um rosto na cena, etc.)
        """
        faces = self.app.get(bgr_image)
        if not faces:
            return None, None, None, 0

        # Se houver mais de um rosto na imagem, usa o de maior área
        # (mais próximo da câmera) — mesmo critério que a maioria dos
        # leitores faciais embarcados usa.
        faces.sort(
            key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]),
            reverse=True,
        )
        best = faces[0]
        bbox = tuple(int(v) for v in best.bbox)

        kps = None
        raw_kps = getattr(best, "kps", None)
        if raw_kps is not None:
            kps = [(float(p[0]), float(p[1])) for p in raw_kps]

        return best.normed_embedding, bbox, kps, len(faces)

    def get_embedding(self, bgr_image: np.ndarray) -> Optional[np.ndarray]:
        """Atalho para quem só precisa do embedding (ex.: cadastro por linha de comando)."""
        embedding, _bbox, _kps, _count = self.analyze(bgr_image)
        return embedding
