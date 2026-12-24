"""
matching.py — armazenamento e comparação de templates faciais (embeddings).

Simula, em um arquivo JSON local, o que na proposta corresponde a uma tabela
PostgreSQL com a extensão pgvector: cada aluno pode ter um ou mais vetores
(embeddings) salvos — uma captura por foto/webcam — e a identificação é
feita comparando um novo vetor com TODOS os embeddings salvos de TODOS os
alunos (busca 1:N).

Guardar mais de um embedding por pessoa é proposital: aumenta a chance de
reconhecer a mesma pessoa em ângulos/iluminação diferentes, reduzindo a
necessidade de recadastro repetido — o mesmo problema apontado na seção 8.3
da proposta sobre o leitor facial atual só "ver" o rosto de um jeito.

Este módulo não depende de nenhuma biblioteca de reconhecimento facial —
só de matemática vetorial simples — para que a lógica de matching possa ser
testada isoladamente, inclusive sem o modelo de reconhecimento baixado.
"""

import json
import os
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from facial import dpapi

# Dados ficam na raiz do projeto (db/), fora do pacote e fora do git.
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(PROJECT_DIR, "db", "templates.json")

# Limiar de similaridade (cosseno). Embeddings do ArcFace/InsightFace, quando
# normalizados, tipicamente usam algo entre 0.35 e 0.55 como limiar — precisa
# ser calibrado com dados reais antes de qualquer uso em produção (seção 8.3
# da proposta). Este valor é só um ponto de partida razoável para o protótipo.
DEFAULT_THRESHOLD = 0.45

# O pywebview atende cada chamada do JS numa thread própria: sem esta trava,
# dois cadastros simultâneos fariam load/save cruzados e um apagaria o outro.
# RLock porque enroll/remove chamam load_db/save_db com a trava já tomada.
_db_lock = threading.RLock()


def _normalize_entry(entry: Any) -> Dict[str, Any]:
    """
    Aceita tanto o formato atual (dict com "embeddings", "last_enrolled",
    "matricula" e "categoria") quanto o formato antigo do protótipo (uma
    lista de números = um único embedding por pessoa), para não quebrar
    bancos já salvos por uma versão anterior deste protótipo.
    """
    if isinstance(entry, list):
        return {
            "embeddings": [entry],
            "last_enrolled": None,
            "matricula": None,
            "categoria": None,
        }
    entry = dict(entry)
    entry.setdefault("embeddings", [])
    entry.setdefault("last_enrolled", None)
    entry.setdefault("matricula", None)
    entry.setdefault("categoria", None)
    return entry


def load_db() -> Dict[str, Dict[str, Any]]:
    with _db_lock:
        if not os.path.exists(DB_PATH):
            return {}
        with open(DB_PATH, "rb") as f:
            data = f.read()
        is_plain = data.lstrip().startswith(b"{")
        raw = json.loads(data if is_plain else dpapi.unprotect(data))
        if is_plain and dpapi.AVAILABLE:
            # Banco gravado antes da criptografia: regrava já cifrado.
            save_db(raw)
    return {name: _normalize_entry(entry) for name, entry in raw.items()}


def save_db(db: Dict[str, Dict[str, Any]]) -> None:
    # Grava num temporário e troca de uma vez: se o processo cair no meio,
    # o templates.json antigo continua inteiro em vez de ficar truncado.
    data = json.dumps(db).encode("utf-8")
    # shortcut: fora do Windows (só testes/CI, o app é Windows) grava sem
    # cifrar; trocar por criptografia portável se o app rodar em outro SO.
    if dpapi.AVAILABLE:
        data = dpapi.protect(data)
    with _db_lock:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        tmp_path = DB_PATH + ".tmp"
        with open(tmp_path, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, DB_PATH)


def enroll(
    name: str,
    embedding: np.ndarray,
    matricula: Optional[str] = None,
    categoria: Optional[str] = None,
) -> None:
    """
    Adiciona uma nova captura (embedding) para a pessoa. Se a pessoa já
    existir, o novo embedding é somado aos anteriores — não substitui —
    assim várias fotos da mesma pessoa aumentam a robustez do
    reconhecimento em vez de se perderem.

    matricula/categoria são metadados opcionais (não usados na comparação
    de rostos) só para exibição na interface — se informados, atualizam o
    que já estava salvo; se omitidos, o que já existia é preservado.
    """
    with _db_lock:
        db = load_db()
        _add_embeddings(db, name, [embedding], matricula, categoria)
        save_db(db)


def enroll_new(
    name: str,
    embeddings: List[np.ndarray],
    matricula: Optional[str] = None,
    categoria: Optional[str] = None,
) -> bool:
    """
    Cadastra uma pessoa NOVA com todas as capturas numa única gravação.
    Retorna False, sem gravar nada, se o nome já existir: o nome é a chave
    do banco, então aceitar um homônimo misturaria os rostos de duas pessoas
    (e um clique duplo em "Confirmar" duplicaria as capturas).
    Maiúsculas e espaços extras não diferenciam nomes.
    Para somar capturas a alguém já cadastrado, use add_to_existing().
    """
    with _db_lock:
        db = load_db()
        if _name_key(name) in {_name_key(existing) for existing in db}:
            return False
        _add_embeddings(db, name, embeddings, matricula, categoria)
        save_db(db)
        return True


def _name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


def add_to_existing(
    name: str, embedding: np.ndarray, threshold: float = DEFAULT_THRESHOLD
) -> Optional[str]:
    """
    Soma uma captura a quem já está cadastrado. Retorna None se gravou, ou o
    código do erro. Diferente de enroll(), nunca cria a pessoa (ela pode ter
    sido removida enquanto a captura esperava) e recusa rosto de outra pessoa.
    """
    with _db_lock:
        db = load_db()
        if name not in db:
            return "pessoa_inexistente"
        stored = db[name]["embeddings"]
        if not any(cosine_similarity(embedding, np.array(e)) >= threshold for e in stored):
            return "outra_pessoa"
        _add_embeddings(db, name, [embedding], None, None)
        save_db(db)
        return None


def same_person(embeddings: List[np.ndarray], threshold: float = DEFAULT_THRESHOLD) -> bool:
    """True se todas as capturas são do mesmo rosto que a primeira."""
    return all(cosine_similarity(embeddings[0], e) >= threshold for e in embeddings[1:])


def _add_embeddings(
    db: Dict[str, Dict[str, Any]],
    name: str,
    embeddings: List[np.ndarray],
    matricula: Optional[str],
    categoria: Optional[str],
) -> None:
    entry = db.get(
        name, {"embeddings": [], "last_enrolled": None, "matricula": None, "categoria": None}
    )
    entry["embeddings"].extend(np.asarray(e, dtype=float).tolist() for e in embeddings)
    entry["last_enrolled"] = datetime.now().isoformat()
    if matricula:
        entry["matricula"] = matricula
    if categoria:
        entry["categoria"] = categoria
    db[name] = entry


def remove(name: str) -> bool:
    """
    Remove todos os embeddings de uma pessoa. Retorna True se removeu,
    False se a pessoa não estava cadastrada.

    Corresponde, na proposta, ao caso de exclusão de cadastro facial
    (seção 6: "Atualizações e exclusões de cadastro facial têm efeito
    imediato, pois o banco é único").
    """
    with _db_lock:
        db = load_db()
        if name not in db:
            return False
        del db[name]
        save_db(db)
        return True


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    a = a / (np.linalg.norm(a) + 1e-10)
    b = b / (np.linalg.norm(b) + 1e-10)
    return float(np.dot(a, b))


def find_best_match(
    embedding: np.ndarray, threshold: float = DEFAULT_THRESHOLD
) -> Tuple[Optional[str], float]:
    """
    Busca 1:N: compara o embedding recebido com TODOS os embeddings
    salvos de TODAS as pessoas, e retorna (nome, similaridade) da pessoa
    cujo melhor embedding for mais parecido, se acima do limiar.
    Se ninguém bater, retorna (None, melhor_similaridade_encontrada).
    """
    db = load_db()
    best_name = None
    best_score = -1.0
    query = np.array(embedding, dtype=float)

    for name, entry in db.items():
        for stored in entry.get("embeddings", []):
            score = cosine_similarity(query, np.array(stored, dtype=float))
            if score > best_score:
                best_score = score
                best_name = name

    if best_score >= threshold:
        return best_name, best_score
    return None, best_score
