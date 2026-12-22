"""
recognize.py — identifica um rosto comparando com o "banco" local.

Corresponde, na proposta, ao passo de identificação na catraca: a webcam só
captura a imagem; TODA a inteligência (detecção do rosto, geração do
embedding, comparação 1:N) roda aqui, do lado do sistema — não em nenhum
hardware de leitor facial.

Também mede o tempo gasto em cada etapa, para permitir validar a meta de
latência da seção 8.4 da proposta (p95 < 800ms) num PC comum, sem GPU.

Uso:
    python -m scripts.recognize --image caminho/para/foto_teste.jpg
    python -m scripts.recognize --webcam
"""

import argparse
import sys
import time

import cv2

from facial.face_engine import FaceEngine
from facial.matching import DEFAULT_THRESHOLD, find_best_match


def main() -> None:
    parser = argparse.ArgumentParser(description="Identifica um rosto no protótipo.")
    parser.add_argument("--image", help="Caminho de uma foto para testar")
    parser.add_argument(
        "--webcam", action="store_true", help="Rodar identificação contínua pela webcam"
    )
    parser.add_argument(
        "--model",
        default="buffalo_sc",
        help="Pack de modelo do InsightFace (padrão: buffalo_sc, leve/CPU)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD,
        help=f"Limiar de similaridade de cosseno (padrão: {DEFAULT_THRESHOLD})",
    )
    args = parser.parse_args()

    if not args.image and not args.webcam:
        parser.error("informe --image <arquivo> ou --webcam")

    print(f"Carregando modelo ({args.model})... (primeira vez baixa o modelo, precisa de internet)")
    engine = FaceEngine(model_name=args.model)

    if args.image:
        frame = cv2.imread(args.image)
        if frame is None:
            print(f"Não foi possível abrir a imagem: {args.image}", file=sys.stderr)
            sys.exit(1)
        _identify_and_report(engine, frame, args.threshold)
        return

    _run_webcam_loop(engine, args.threshold)


def _identify_and_report(engine: FaceEngine, frame, threshold: float) -> None:
    t0 = time.perf_counter()
    embedding = engine.get_embedding(frame)
    t1 = time.perf_counter()

    if embedding is None:
        print(f"Nenhum rosto detectado. (detecção: {(t1 - t0) * 1000:.0f} ms)")
        return

    name, score = find_best_match(embedding, threshold=threshold)
    t2 = time.perf_counter()

    total_ms = (t2 - t0) * 1000
    detect_ms = (t1 - t0) * 1000
    match_ms = (t2 - t1) * 1000

    if name:
        print(f"Identificado: {name} (similaridade={score:.3f})")
    else:
        print(f"Não identificado (melhor similaridade={score:.3f}, abaixo do limiar {threshold})")

    print(
        f"Tempo: detecção+embedding={detect_ms:.0f}ms, "
        f"busca={match_ms:.0f}ms, total={total_ms:.0f}ms"
    )


def _run_webcam_loop(engine: FaceEngine, threshold: float) -> None:
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("Não foi possível acessar a webcam.", file=sys.stderr)
        sys.exit(1)

    print("Identificação contínua rodando. Pressione ESC para sair.")
    last_run = 0.0
    interval = 1.0  # roda a identificação no máximo 1x por segundo

    while True:
        ok, frame = cap.read()
        if not ok:
            break

        now = time.time()
        if now - last_run >= interval:
            last_run = now
            _identify_and_report(engine, frame, threshold)

        cv2.imshow("Identificacao facial - prototipo", frame)
        if (cv2.waitKey(1) & 0xFF) == 27:
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
