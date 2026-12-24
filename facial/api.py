"""
api.py — ponte entre a interface web (HTML/CSS/JS, rodando dentro da janela
pywebview) e a lógica de reconhecimento facial em Python.

Todo método público da classe Api é chamável do JavaScript via
`pywebview.api.<nome>(...)`. Este
arquivo troca a "porta de entrada" da interface: antes era Tkinter,
agora é HTML/CSS/JS dentro de uma janela desktop (pywebview).

A câmera em si (acesso ao dispositivo, nomes reais, captura de frames) é
responsabilidade do navegador embutido no pywebview, via getUserMedia — o
Python só recebe frames já capturados (como uma imagem JPEG em base64) para
analisar. Isso também elimina a necessidade de pygrabber/DirectShow: o
próprio navegador já devolve o nome real de cada câmera.
"""

import base64
import threading
import time
from typing import Optional

import cv2
import numpy as np

from facial import quality
from facial.face_engine import FaceEngine
from facial.historico import log_identification, read_logs, remove_person_logs
from facial.liveness import LivenessCheck
from facial.matching import (
    DEFAULT_THRESHOLD,
    add_to_existing,
    enroll_new,
    find_best_match,
    load_db,
    remove,
    same_person,
)

APP_VERSION = "v15"
MODEL_NAME = "buffalo_sc"


def _decode_data_url(data_url: str) -> Optional[np.ndarray]:
    """Converte uma imagem 'data:image/jpeg;base64,...' (vinda de um
    <canvas> do navegador) num frame BGR — o formato que o OpenCV e o
    InsightFace esperam."""
    try:
        _header, b64data = data_url.split(",", 1)
        raw = base64.b64decode(b64data)
        arr = np.frombuffer(raw, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        return None


def _encode_jpeg(frame: np.ndarray, quality_pct: int = 80) -> str:
    """Converte um frame BGR de volta para 'data:image/jpeg;base64,...' —
    usado para devolver miniaturas (recortes de rosto) pra interface."""
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality_pct])
    if not ok:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(buf).decode("ascii")


def _crop_face(frame: np.ndarray, bbox) -> np.ndarray:
    h, w = frame.shape[:2]
    x1 = max(0, min(bbox[0], w))
    y1 = max(0, min(bbox[1], h))
    x2 = max(0, min(bbox[2], w))
    y2 = max(0, min(bbox[3], h))
    crop = frame[y1:y2, x1:x2]
    return crop if crop.size else frame


class Api:
    """Exposta ao JS como `window.pywebview.api`."""

    def __init__(self):
        self._engine: Optional[FaceEngine] = None
        self.engine_error: Optional[str] = None
        self.threshold = DEFAULT_THRESHOLD
        self._liveness = LivenessCheck()
        self._window = None  # setado em main.py; prefixo _ impede o pywebview de percorrer o objeto .NET da janela
        self._maximized = False
        self.frameless = True  # main.py sobrescreve com o valor real de FRAMELESS
        self._engine_loading = False
        self._engine_lock = threading.Lock()
        self.retry_engine()

    # ------------------------------------------------------------------
    # Controles da janela (usados pela barra de título customizada em
    # static/index.html + app.js, já que frameless=True remove os botões
    # nativos do Windows).
    # ------------------------------------------------------------------
    def window_minimize(self) -> None:
        if self._window:
            self._window.minimize()

    def window_toggle_maximize(self) -> None:
        # maximize/restore (e não toggle_fullscreen) para respeitar a barra
        # de tarefas, como o botão maximizar nativo do Windows.
        if not self._window:
            return
        if self._maximized:
            self._window.restore()
        else:
            self._window.maximize()
        self._maximized = not self._maximized

    def window_close(self) -> None:
        if self._window:
            self._window.destroy()

    def retry_engine(self) -> dict:
        """(Re)inicia o carregamento do modelo em segundo plano. Chamado no
        início e pelo botão "tentar de novo" quando a carga falhou (ex.: sem
        internet no primeiro download) — antes disso só reiniciando o app."""
        with self._engine_lock:
            if self._engine is not None or self._engine_loading:
                return {"ok": False, "erro": "ja_carregando_ou_pronto"}
            self._engine_loading = True
            self.engine_error = None
        threading.Thread(target=self._load_engine, daemon=True).start()
        return {"ok": True}

    def _load_engine(self) -> None:
        try:
            self._engine = FaceEngine(model_name=MODEL_NAME)
        except Exception as exc:  # modelo pode falhar por falta de internet, etc.
            self.engine_error = str(exc)
        finally:
            self._engine_loading = False

    def _engine_unavailable(self) -> str:
        """Código de erro para quando o modelo não está pronto: distingue
        'ainda carregando' de 'falhou', para a tela não esperar para sempre."""
        return "modelo_erro" if self.engine_error else "modelo_carregando"

    # ---------------- estado geral ----------------
    def get_state(self) -> dict:
        db = load_db()
        return {
            "app_version": APP_VERSION,
            "model_name": MODEL_NAME,
            "engine_ready": self._engine is not None,
            "engine_error": self.engine_error,
            "people_count": len(db),
            "threshold": self.threshold,
            "frameless": self.frameless,
        }

    # ---------------- painel de qualidade (ao vivo) ----------------
    def preview_quality(self, data_url: str) -> dict:
        if self._engine is None:
            return {"erro": self._engine_unavailable()}
        frame = _decode_data_url(data_url)
        if frame is None:
            return {"erro": "frame_invalido"}
        _embedding, bbox, kps, num_faces = self._engine.analyze(frame)
        q = quality.assess(frame, bbox, kps)
        return {
            "bbox": list(bbox) if bbox else None,
            "kps": [list(p) for p in kps] if kps else None,
            "num_faces": num_faces,
            "quality": q,
        }

    # ---------------- identificação ----------------
    def identify(self, data_url: str, origem: str = "webcam") -> dict:
        if self._engine is None:
            return {"erro": self._engine_unavailable()}
        frame = _decode_data_url(data_url)
        if frame is None:
            return {"erro": "frame_invalido"}

        t0 = time.perf_counter()
        embedding, bbox, kps, num_faces = self._engine.analyze(frame)
        t1 = time.perf_counter()
        detect_ms = (t1 - t0) * 1000
        # Fora da medição de tempo; vai junto para o painel de qualidade, que
        # na identificação por foto não recebe o loop da câmera.
        q = quality.assess(frame, bbox, kps)

        if embedding is None:
            # Na webcam contínua, cena vazia não é tentativa de acesso: gravar
            # uma linha por segundo escondia as identificações de verdade.
            if origem == "webcam":
                self._liveness.reset()  # quem entrar em cena depois precisa provar de novo
            else:
                log_identification(origem, "sem_rosto", None, None, self.threshold, num_faces, detect_ms)
            return {
                "resultado": "sem_rosto", "nome": None, "similaridade": None,
                "tempo_ms": round(detect_ms, 1), "num_faces": num_faces, "bbox": None,
                "quality": q,
            }

        name, score = find_best_match(embedding, threshold=self.threshold)
        if score < 0:  # banco vazio (-1) ou nada parecido: não há similaridade a mostrar
            score = None
        t2 = time.perf_counter()
        total_ms = (t2 - t0) * 1000
        resultado = "identificado" if name else "nao_identificado"
        if origem == "webcam":
            known = name or self._liveness.name
            prova = self._liveness.update(name, embedding, kps, self.threshold)
            if prova == "aprovado":
                # De lado a similaridade pode cair, mas o rosto já foi conferido com o do início.
                name, resultado = known, "identificado"
            elif prova == "pendente":
                name, resultado = known, "prova_de_vida"
            elif prova == "expirado":
                name, resultado = known, "sem_prova_de_vida"
        if resultado != "prova_de_vida":  # desafio em andamento ainda não é um resultado
            log_identification(origem, resultado, name, score, self.threshold, num_faces, total_ms)
        return {
            "resultado": resultado, "nome": name, "similaridade": None if score is None else round(score, 4),
            "tempo_ms": round(total_ms, 1), "num_faces": num_faces,
            "bbox": list(bbox) if bbox else None,
            "quality": q,
            "lado": self._liveness.side if resultado == "prova_de_vida" else None,
        }

    # ---------------- cadastro guiado (wizard) ----------------
    def wizard_capture(self, data_url: str, reference: Optional[list] = None) -> dict:
        """Analisa um frame durante o cadastro guiado. Se a qualidade for
        boa o suficiente, devolve o embedding (pra ficar guardado em memória
        no JS até 'Confirmar cadastro') e uma miniatura do rosto recortado.
        `reference` é a primeira captura do cadastro: rosto diferente dela é
        recusado na hora, sem esperar a confirmação."""
        if self._engine is None:
            return {"aprovado": False, "erro": self._engine_unavailable()}
        frame = _decode_data_url(data_url)
        if frame is None:
            return {"aprovado": False, "erro": "frame_invalido"}
        embedding, bbox, kps, _num_faces = self._engine.analyze(frame)
        q = quality.assess(frame, bbox, kps)
        if not q["aprovado"] or embedding is None:
            return {"aprovado": False, "quality": q, "bbox": list(bbox) if bbox else None}
        if reference and not same_person([np.array(reference, dtype=float), embedding], self.threshold):
            return {"aprovado": False, "outra_pessoa": True, "quality": q, "bbox": list(bbox)}
        thumb = _encode_jpeg(cv2.resize(_crop_face(frame, bbox), (128, 128)))
        return {
            "aprovado": True, "quality": q, "bbox": list(bbox),
            "embedding": embedding.astype(float).tolist(), "thumb": thumb,
        }

    def _enroll_new(
        self, name: str, matricula: str, categoria: str, embeddings: list, allow_similar: bool
    ) -> dict:
        if not allow_similar:
            # Só avisa, não bloqueia: gêmeos passam do limiar e são pessoas diferentes.
            for emb in embeddings:
                similar, _score = find_best_match(emb, threshold=self.threshold)
                if similar:
                    return {"ok": False, "erro": "rosto_existente", "pessoa": similar}
        created = enroll_new(name, embeddings, matricula=(matricula or None), categoria=(categoria or None))
        return {"ok": True} if created else {"ok": False, "erro": "nome_existente"}

    def enroll_person(
        self, name: str, matricula: str, categoria: str, embeddings: list, allow_similar: bool = False
    ) -> dict:
        name = (name or "").strip()
        if not name:
            return {"ok": False, "erro": "nome_vazio"}
        if not embeddings:
            return {"ok": False, "erro": "sem_capturas"}
        embeddings = [np.array(emb, dtype=float) for emb in embeddings]
        if not same_person(embeddings, self.threshold):
            return {"ok": False, "erro": "outra_pessoa"}
        return self._enroll_new(name, matricula, categoria, embeddings, allow_similar)

    def enroll_from_photo(
        self, name: str, matricula: str, categoria: str, data_url: str, allow_similar: bool = False
    ) -> dict:
        name = (name or "").strip()
        if not name:
            return {"ok": False, "erro": "nome_vazio"}
        if self._engine is None:
            return {"ok": False, "erro": self._engine_unavailable()}
        frame = _decode_data_url(data_url)
        if frame is None:
            return {"ok": False, "erro": "frame_invalido"}
        embedding, bbox, kps, num_faces = self._engine.analyze(frame)
        if embedding is None:
            return {"ok": False, "erro": "sem_rosto"}
        if num_faces > 1:
            return {"ok": False, "erro": "varios_rostos"}
        motivos = quality.photo_problems(quality.assess(frame, bbox, kps))
        if motivos:
            return {"ok": False, "erro": "qualidade_ruim", "motivos": motivos}
        return self._enroll_new(name, matricula, categoria, [embedding], allow_similar)

    def add_capture(self, name: str, data_url: str) -> dict:
        if self._engine is None:
            return {"ok": False, "erro": self._engine_unavailable()}
        frame = _decode_data_url(data_url)
        if frame is None:
            return {"ok": False, "erro": "frame_invalido"}
        embedding = self._engine.get_embedding(frame)
        if embedding is None:
            return {"ok": False, "erro": "sem_rosto"}
        erro = add_to_existing(name, embedding, self.threshold)
        return {"ok": False, "erro": erro} if erro else {"ok": True}

    # ---------------- pessoas cadastradas ----------------
    def get_people(self) -> list:
        db = load_db()
        people = [
            {
                "nome": name,
                "matricula": entry.get("matricula"),
                "categoria": entry.get("categoria"),
                "capturas": len(entry.get("embeddings", [])),
                "last_enrolled": entry.get("last_enrolled"),
                # Cadastros antigos podem ter capturas de mais de uma pessoa.
                "revisar": not same_person([np.array(e) for e in entry["embeddings"]], self.threshold),
            }
            for name, entry in db.items()
        ]
        people.sort(key=lambda p: p["nome"].lower())
        return people

    def remove_person(self, name: str) -> dict:
        removed = remove(name)
        if removed:
            remove_person_logs(name)  # LGPD: o histórico da pessoa sai junto
        return {"ok": removed}

    # ---------------- log de reconhecimento ----------------
    def get_logs(self, limit: int = 50) -> list:
        return read_logs(limit)
