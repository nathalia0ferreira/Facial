"""
enroll.py — cadastra o rosto de uma pessoa no "banco" local (db/templates.json).

Corresponde, na proposta, ao passo de cadastro facial: a webcam captura uma
foto, o sistema (não o hardware) gera o embedding e o guarda. Num sistema
real, esse embedding seria uma linha numa tabela PostgreSQL com pgvector,
em vez de um JSON local — a lógica de extração e comparação é a mesma.

Uso:
    python -m scripts.enroll --name "Fulano de Tal" --image caminho/para/foto.jpg
    python -m scripts.enroll --name "Fulano de Tal" --webcam
    python -m scripts.enroll --remove "Fulano de Tal"
"""

import argparse
import sys

import cv2

from facial.face_engine import FaceEngine
from facial.historico import remove_person_logs
from facial.matching import enroll, remove


def main() -> None:
    parser = argparse.ArgumentParser(description="Cadastra ou remove um rosto no protótipo.")
    parser.add_argument("--name", help="Nome da pessoa a cadastrar")
    parser.add_argument("--image", help="Caminho de uma foto do rosto")
    parser.add_argument(
        "--webcam", action="store_true", help="Capturar a foto pela webcam"
    )
    parser.add_argument(
        "--remove", metavar="NOME", help="Remove o cadastro de uma pessoa pelo nome"
    )
    parser.add_argument(
        "--model",
        default="buffalo_sc",
        help="Pack de modelo do InsightFace (padrão: buffalo_sc, leve/CPU)",
    )
    args = parser.parse_args()

    if args.remove:
        ok = remove(args.remove)
        if ok:
            remove_person_logs(args.remove)  # mesmo comportamento da interface
            print(f"Removido: {args.remove}")
        else:
            print(f"'{args.remove}' não estava cadastrado.", file=sys.stderr)
            sys.exit(1)
        return

    if not args.name:
        parser.error("informe --name (para cadastrar) ou --remove (para remover)")
    if not args.image and not args.webcam:
        parser.error("informe --image <arquivo> ou --webcam")

    if args.webcam:
        frame = _capture_from_webcam()
    else:
        frame = cv2.imread(args.image)
        if frame is None:
            print(f"Não foi possível abrir a imagem: {args.image}", file=sys.stderr)
            sys.exit(1)

    print(f"Carregando modelo ({args.model})... (primeira vez baixa o modelo, precisa de internet)")
    engine = FaceEngine(model_name=args.model)

    embedding = engine.get_embedding(frame)
    if embedding is None:
        print("Nenhum rosto detectado na imagem. Cadastro não realizado.", file=sys.stderr)
        sys.exit(1)

    enroll(args.name, embedding)
    print(f"Cadastrado: {args.name} (embedding de {len(embedding)} dimensões)")


def _capture_from_webcam():
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("Não foi possível acessar a webcam.", file=sys.stderr)
        sys.exit(1)

    print("Pressione ESPAÇO para capturar a foto, ESC para cancelar.")
    frame = None
    while True:
        ok, preview = cap.read()
        if not ok:
            break
        cv2.imshow("Cadastro facial - protótipo", preview)
        key = cv2.waitKey(1) & 0xFF
        if key == 27:  # ESC
            break
        if key == 32:  # ESPAÇO
            frame = preview
            break

    cap.release()
    cv2.destroyAllWindows()

    if frame is None:
        print("Captura cancelada.", file=sys.stderr)
        sys.exit(1)
    return frame


if __name__ == "__main__":
    main()
