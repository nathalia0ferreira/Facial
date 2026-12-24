"""
historico.py — grava um histórico de identificações em CSV, para estudo/calibração
posterior (ex.: escolher um limiar melhor, comparar tempos de resposta,
ver quantos "não identificados" a pessoa certa teve, etc.).

Isto é diferente de matching.py: matching.py guarda o "banco" de pessoas
cadastradas (o que é comparado). Este arquivo guarda um histórico de
TENTATIVAS de identificação (o resultado de cada comparação), uma linha
por tentativa. Só perde linhas quando uma pessoa é removida
(remove_person_logs), para não manter histórico de quem saiu do cadastro.
"""

import csv
import os
import threading
from datetime import datetime
from typing import Optional

# Dados ficam na raiz do projeto (logs/), fora do pacote e fora do git.
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(PROJECT_DIR, "logs")
LOG_PATH = os.path.join(LOG_DIR, "identificacoes.csv")

FIELDNAMES = [
    "timestamp",
    "origem",
    "resultado",
    "nome",
    "similaridade",
    "limiar",
    "faces_detectadas",
    "tempo_ms",
]

# Uma chamada do JS por thread: a trava evita linhas intercaladas e que a
# limpeza de remove_person_logs apague uma linha gravada no meio dela.
_log_lock = threading.Lock()


def log_identification(
    origem: str,
    resultado: str,
    nome: Optional[str],
    similaridade: Optional[float],
    limiar: float,
    faces_detectadas: Optional[int],
    tempo_ms: float,
) -> None:
    """
    Adiciona uma linha ao histórico de identificações (cria o arquivo e o
    cabeçalho na primeira chamada).

    origem: "webcam" ou "foto"
    resultado: "identificado", "nao_identificado", "sem_rosto" ou
               "sem_prova_de_vida" (reconhecido, mas não virou o rosto)
    nome: nome da pessoa identificada, ou None
    similaridade: melhor similaridade encontrada na comparação, ou None
                  quando nenhum rosto foi detectado
    """
    with _log_lock:
        _append_row(origem, resultado, nome, similaridade, limiar, faces_detectadas, tempo_ms)


def _append_row(origem, resultado, nome, similaridade, limiar, faces_detectadas, tempo_ms) -> None:
    os.makedirs(LOG_DIR, exist_ok=True)
    is_new = not os.path.exists(LOG_PATH)
    with open(LOG_PATH, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        if is_new:
            writer.writeheader()
        writer.writerow(
            {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "origem": origem,
                "resultado": resultado,
                "nome": nome or "",
                "similaridade": f"{similaridade:.4f}" if similaridade is not None else "",
                "limiar": limiar,
                "faces_detectadas": faces_detectadas if faces_detectadas is not None else "",
                "tempo_ms": f"{tempo_ms:.1f}",
            }
        )


def read_logs(limit: int = 50) -> list:
    """Linhas mais recentes primeiro. Lê sob a trava porque, no Windows, um
    arquivo aberto aqui faria o os.replace de remove_person_logs falhar."""
    with _log_lock:
        if not os.path.exists(LOG_PATH):
            return []
        with open(LOG_PATH, "r", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    rows.reverse()
    return rows[:limit]


def remove_person_logs(nome: str) -> int:
    """
    Apaga do histórico todas as linhas da pessoa (LGPD: ao remover o
    cadastro, o registro de quando ela foi identificada também sai).
    Retorna quantas linhas foram removidas.
    """
    with _log_lock:
        if not os.path.exists(LOG_PATH):
            return 0
        with open(LOG_PATH, "r", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        kept = [r for r in rows if r.get("nome") != nome]
        removed = len(rows) - len(kept)
        if removed == 0:
            return 0
        tmp_path = LOG_PATH + ".tmp"
        with open(tmp_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDNAMES, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(kept)
        os.replace(tmp_path, LOG_PATH)
        return removed
