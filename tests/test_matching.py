"""
test_matching.py — valida a lógica de armazenamento/comparação com dados
sintéticos (sem depender do InsightFace nem de imagens reais).

Isso testa a mesma lógica que enroll.py/recognize.py/api.py usam por baixo
dos panos: gerar vetores "parecidos" (mesma pessoa, pequena variação) deve
resultar em similaridade alta e reconhecimento correto; vetores diferentes
(pessoas diferentes) devem ficar abaixo do limiar; cadastrar de novo a mesma
pessoa deve ACUMULAR embeddings (não substituir); remover uma pessoa deve
tirá-la de futuras buscas; e o formato antigo do banco (um embedding por
pessoa) continua sendo lido corretamente.

Rodar da raiz do projeto com: python -m tests.test_matching
"""

import csv
import json
import os
import tempfile

import numpy as np

from facial import historico, liveness, matching, quality


def _random_unit_vector(dim: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.normal(size=dim)
    return v / np.linalg.norm(v)


def run_tests() -> None:
    # Usa um arquivo de banco temporário, para não sujar db/templates.json
    with tempfile.TemporaryDirectory() as tmp:
        matching.DB_PATH = os.path.join(tmp, "templates.json")

        dim = 512  # mesma dimensão usada pelo InsightFace (buffalo_*)

        # "Pessoa A": vetor base + uma segunda captura com pequeno ruído
        base_a = _random_unit_vector(dim, seed=1)
        noisy_a = base_a + np.random.default_rng(2).normal(scale=0.05, size=dim)
        noisy_a = noisy_a / np.linalg.norm(noisy_a)

        # "Pessoa B": vetor completamente diferente
        base_b = _random_unit_vector(dim, seed=99)

        matching.enroll("Pessoa A", base_a)
        matching.enroll("Pessoa B", base_b)

        # Teste 1: uma nova captura da Pessoa A deve ser reconhecida como A
        name, score = matching.find_best_match(noisy_a)
        assert name == "Pessoa A", f"esperado 'Pessoa A', obtido {name!r} (score={score:.3f})"
        print(f"[OK] Pessoa A reconhecida corretamente (similaridade={score:.3f})")

        # Teste 2: um rosto de uma terceira pessoa (aleatório) não deve bater
        # com ninguém (similaridade abaixo do limiar)
        stranger = _random_unit_vector(dim, seed=777)
        name, score = matching.find_best_match(stranger)
        assert name is None, f"esperado None (não identificado), obtido {name!r} (score={score:.3f})"
        print(f"[OK] Pessoa desconhecida corretamente não identificada (melhor similaridade={score:.3f})")

        # Teste 3: cosine_similarity de um vetor com ele mesmo deve ser ~1.0
        sim = matching.cosine_similarity(base_a, base_a)
        assert abs(sim - 1.0) < 1e-6, f"esperado ~1.0, obtido {sim}"
        print(f"[OK] Similaridade de um vetor consigo mesmo = {sim:.6f}")

        # Teste 4: cadastrar de novo a mesma pessoa ACUMULA um embedding a
        # mais (não cria uma pessoa nova, nem substitui o embedding antigo)
        second_capture_a = _random_unit_vector(dim, seed=55)
        matching.enroll("Pessoa A", second_capture_a)
        db = matching.load_db()
        assert len(db) == 2, "novo cadastro não deveria criar uma pessoa nova"
        assert len(db["Pessoa A"]["embeddings"]) == 2, "Pessoa A deveria ter 2 capturas salvas"
        print("[OK] Novo cadastro da mesma pessoa soma um embedding (não duplica pessoa nem substitui)")

        # Teste 4b: a primeira captura continua reconhecendo a pessoa
        name, score = matching.find_best_match(noisy_a)
        assert name == "Pessoa A", "a captura antiga deveria continuar reconhecendo Pessoa A"
        print("[OK] Captura antiga continua reconhecendo a pessoa após um novo cadastro")

        # Teste 4c: a data do último cadastro é registrada
        assert db["Pessoa A"]["last_enrolled"] is not None, "last_enrolled deveria estar preenchido"
        print("[OK] Data do último cadastro é registrada")

        # Teste 5: remover uma pessoa tira ela do banco e de futuras buscas
        # (mesmo tendo múltiplos embeddings salvos)
        removed = matching.remove("Pessoa A")
        assert removed is True, "remove() deveria retornar True para pessoa existente"
        db = matching.load_db()
        assert "Pessoa A" not in db, "Pessoa A ainda está no banco após remove()"
        name, score = matching.find_best_match(second_capture_a)
        assert name is None, f"Pessoa A removida não deveria mais ser identificada, obtido {name!r}"
        print("[OK] Remoção de pessoa funciona, mesmo com múltiplos embeddings salvos")

        # Teste 6: remover pessoa inexistente retorna False, sem quebrar
        removed = matching.remove("Ninguém Aqui")
        assert removed is False, "remove() deveria retornar False para pessoa inexistente"
        print("[OK] Remover pessoa inexistente retorna False sem erro")

        # Teste 7: compatibilidade com o formato antigo do banco (um único
        # embedding salvo como lista simples, sem "embeddings"/"last_enrolled")
        legacy_path = os.path.join(tmp, "legacy.json")
        with open(legacy_path, "w", encoding="utf-8") as f:
            json.dump({"Legado": base_b.tolist()}, f)
        matching.DB_PATH = legacy_path
        db = matching.load_db()
        assert db["Legado"]["embeddings"] == [base_b.tolist()], "formato antigo não foi migrado em memória"
        name, score = matching.find_best_match(base_b)
        assert name == "Legado", "pessoa do banco antigo deveria continuar sendo identificável"
        print("[OK] Banco no formato antigo (um embedding por pessoa) continua funcionando")

        # Teste 8: enroll_new grava todas as capturas de uma vez e recusa
        # nome já existente (homônimo / clique duplo), sem alterar o registro.
        matching.DB_PATH = os.path.join(tmp, "novo.json")
        assert matching.enroll_new("Nova", [base_a, noisy_a], matricula="1") is True
        assert matching.enroll_new("Nova", [base_b]) is False, "nome repetido deveria ser recusado"
        db = matching.load_db()
        assert len(db["Nova"]["embeddings"]) == 2, "recusa não pode somar capturas ao registro existente"
        print("[OK] enroll_new recusa nome repetido sem alterar o cadastro existente")

        assert matching.enroll_new("  nova ", [base_b]) is False, "maiúsculas/espaços não criam outra pessoa"
        print("[OK] Nome repetido é recusado mesmo com maiúsculas ou espaços diferentes")

        # Teste 8b: add_to_existing só soma captura da própria pessoa, e nunca
        # recria quem foi removido enquanto a captura esperava
        assert matching.add_to_existing("Nova", base_b) == "outra_pessoa"
        assert matching.add_to_existing("Removida", base_a) == "pessoa_inexistente"
        assert matching.add_to_existing("Nova", noisy_a) is None
        db = matching.load_db()
        assert list(db) == ["Nova"] and len(db["Nova"]["embeddings"]) == 3
        print("[OK] add_to_existing recusa outra pessoa e não recria pessoa removida")

        # Teste 8c: capturas de rostos diferentes não formam um cadastro
        assert matching.same_person([base_a, noisy_a]) is True
        assert matching.same_person([base_a, noisy_a, base_b]) is False
        print("[OK] same_person detecta rosto diferente entre as capturas")

        # Teste 8d: critérios que recusam uma foto de cadastro
        boa = {"iluminacao": ("Boa", 1), "nitidez": ("Regular", 1), "tamanho": ("Grande", 1), "angulo": ("Frontal", 1)}
        assert quality.photo_problems(boa) == []
        assert quality.photo_problems({**boa, "nitidez": ("Ruim", 1), "angulo": ("Lateral", 1)}) == ["nitidez", "angulo"]
        print("[OK] Foto ruim é recusada com os motivos")

        # Teste 9: gravação atômica não deixa o arquivo temporário para trás
        assert not os.path.exists(matching.DB_PATH + ".tmp"), "arquivo .tmp sobrou após save_db"
        print("[OK] save_db grava de forma atômica (sem .tmp residual)")

        # Teste 10: cadastros concorrentes não se apagam (pywebview usa uma
        # thread por chamada do JS)
        import threading
        matching.DB_PATH = os.path.join(tmp, "concorrente.json")
        threads = [
            threading.Thread(target=matching.enroll, args=(f"P{i}", _random_unit_vector(dim, seed=100 + i)))
            for i in range(20)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(matching.load_db()) == 20, "cadastros concorrentes foram perdidos"
        print("[OK] Cadastros concorrentes não se sobrescrevem")

        # Teste 11: no Windows o banco fica cifrado em disco (DPAPI) e o
        # formato antigo em JSON puro é regravado cifrado na primeira leitura
        if matching.dpapi.AVAILABLE:
            with open(matching.DB_PATH, "rb") as f:
                on_disk = f.read()
            assert not on_disk.lstrip().startswith(b"{"), "banco deveria estar cifrado em disco"
            assert b'"embeddings"' not in on_disk, "conteúdo legível no arquivo cifrado"
            assert b'"embeddings"' in matching.dpapi.unprotect(on_disk), "decifrar não devolveu o JSON"
            with open(legacy_path, "rb") as f:
                assert not f.read().lstrip().startswith(b"{"), "banco antigo não foi migrado para cifrado"
            print("[OK] Banco cifrado com DPAPI e banco antigo migrado")
        else:
            print("[--] DPAPI indisponível fora do Windows: teste de criptografia pulado")

        # Teste 12: remover pessoa apaga só as linhas dela do histórico
        historico.LOG_DIR = tmp
        historico.LOG_PATH = os.path.join(tmp, "identificacoes.csv")
        historico.log_identification("webcam", "identificado", "Ana", 0.9, 0.45, 1, 10.0)
        historico.log_identification("webcam", "identificado", "Bruno", 0.8, 0.45, 1, 10.0)
        historico.log_identification("foto", "identificado", "Ana", 0.7, 0.45, 1, 10.0)
        assert historico.remove_person_logs("Ana") == 2
        with open(historico.LOG_PATH, newline="", encoding="utf-8") as f:
            nomes = [r["nome"] for r in csv.DictReader(f)]
        assert nomes == ["Bruno"], f"histórico deveria manter só Bruno, obtido {nomes}"
        assert historico.remove_person_logs("Ninguém") == 0
        print("[OK] Remover pessoa apaga só as linhas dela do histórico")

        # Teste 13: prova de vida. kps = olho esquerdo, olho direito, nariz
        def rosto(nariz_x, largura=100.0):
            return [(0.0, 0.0), (largura, 0.0), (nariz_x, 60.0)]

        def iniciar():
            check = liveness.LivenessCheck()
            assert check.update("Ana", base_a, rosto(50), now=0) == "pendente"
            sinal = 1 if check.side == "direita" else -1
            return check, rosto(50 + 40 * sinal), rosto(50 - 40 * sinal)

        check, virado, _ = iniciar()
        assert check.update(None, noisy_a, virado, now=1) == "aprovado"
        assert check.update("Ana", base_a, rosto(50), now=3) == "aprovado"
        assert check.update("Bruno", base_b, rosto(50), now=4) == "pendente", "outra pessoa prova de novo"

        check, _, lado_errado = iniciar()
        assert check.update("Ana", base_a, lado_errado, now=1) == "pendente"

        check, virado, _ = iniciar()
        assert check.update(None, base_b, virado, now=1) == "pendente", "foto de um, rosto virado de outro"

        check, _, _ = iniciar()
        for t in range(1, 9):  # foto sendo girada: tudo encolhe junto
            assert check.update("Ana", base_a, rosto(50 - 4 * t, 100.0 - 8 * t), now=t) == "pendente"
        assert check.update("Ana", base_a, rosto(50), now=9) == "expirado"

        check, virado, _ = iniciar()
        check.update("Ana", base_a, virado, now=1)
        assert check.update("Ana", base_a, rosto(50), now=30) == "pendente", "a prova perde a validade"
        print("[OK] Prova de vida aceita o rosto virado e recusa foto, lado errado e troca de pessoa")

    print("\nTodos os testes de lógica de matching passaram.")


if __name__ == "__main__":
    run_tests()
