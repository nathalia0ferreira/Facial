# Reconhecimento Facial

Aplicativo desktop que cadastra pessoas e as identifica pela webcam ou por foto, em tempo real, rodando só em CPU. Quem detecta o rosto e reconhece a pessoa é o software: a webcam serve apenas para capturar a imagem, sem leitor facial dedicado.

<!--
  GIF de demonstração (recomendado, 10 a 15 segundos):
  grave um cadastro e uma identificação com o ScreenToGif, salve em docs/demo.gif
  e troque este comentário por:  ![Demonstração do app](docs/demo.gif)
  Use apenas o seu rosto ou o de pessoas que autorizaram por escrito.
-->

## Funcionalidades

- **Cadastro guiado pela webcam:** o app só aceita a captura quando a qualidade é boa e junta 5 capturas da mesma pessoa, com 1 segundo de intervalo entre elas, para reconhecer melhor depois.
- **Cadastro por foto:** a partir de uma imagem do computador. Fotos borradas, escuras, de lado ou com mais de um rosto são recusadas, com o motivo.
- **Identificação contínua** pela webcam ou **por foto**, com a caixa do rosto em verde (identificado) ou vermelho (desconhecido).
- **Painel de qualidade ao vivo:** iluminação, enquadramento, nitidez, tamanho e ângulo do rosto.
- **Gestão de pessoas:** busca, filtro por categoria, nova captura para quem já está cadastrado e remoção.
- **Histórico de identificações** em CSV, com similaridade e tempo de cada tentativa.

<!--
  Capturas de tela (opcional): salve em docs/ e troque este comentário por, por exemplo:
  ![Tela de identificação](docs/identificacao.png)
  ![Cadastro guiado](docs/cadastro.png)
-->

## Como funciona

1. A interface (HTML/JS dentro de uma janela desktop) captura um quadro da webcam e envia ao Python.
2. O **InsightFace** detecta o rosto e gera um *embedding*: um vetor de 512 números que representa o rosto.
3. O módulo de qualidade avalia se a imagem serve para cadastro (luz, nitidez, tamanho, enquadramento e ângulo frontal).
4. Na identificação, o embedding é comparado com **todos** os cadastrados (busca 1:N) por **similaridade de cosseno**. Acima do limiar, a pessoa é reconhecida.

O modelo `buffalo_sc` foi escolhido por ser leve e rodar bem em PCs comuns, sem GPU.

## Decisões técnicas

- **Biometria cifrada (LGPD):** embeddings faciais são dado pessoal sensível. O banco é gravado cifrado com a **DPAPI do Windows**, amarrada à conta do usuário. Não existe arquivo de chave que possa vazar ou ir parar no repositório.
- **Direito à exclusão:** remover uma pessoa apaga o cadastro **e** as linhas dela no histórico.
- **Gravação atômica e concorrência:** o banco é salvo em arquivo temporário e trocado de uma vez (`os.replace`), protegido por trava. Uma queda no meio da gravação não corrompe os cadastros, e chamadas simultâneas da interface não sobrescrevem umas às outras.
- **Cadastro sem duplicidade:** na interface, um nome repetido é recusado, para não misturar rostos de pessoas diferentes nem duplicar capturas com um clique duplo. Se o rosto já parecer cadastrado com outro nome, o app avisa e pede confirmação, porque gêmeos são um caso legítimo. Pela linha de comando, um nome que já existe recebe a nova captura.
- **Um rosto por cadastro:** cada captura é comparada com as da própria pessoa. Se outra pessoa aparecer na câmera, a captura é recusada.
- **Várias capturas por pessoa:** cada nova captura soma ao cadastro em vez de substituir, o que melhora o reconhecimento com luz e ângulos diferentes.
- **Comportamento de app desktop:** barra de título nativa do Windows nas cores do app, janela ajustada à tela e câmera liberada só para a própria página do app, sem pedir permissão como se fosse um site.
- **Dependências com versões fixas**, para que uma atualização de biblioteca não quebre o app sem aviso.

## Tecnologias

| Área | Tecnologia |
| --- | --- |
| Linguagem | Python |
| Reconhecimento facial | InsightFace (ArcFace), ONNX Runtime em CPU |
| Visão computacional | OpenCV, NumPy |
| Interface | HTML, CSS e JavaScript em janela desktop com pywebview (WebView2) |
| Segurança | DPAPI do Windows via `ctypes`, sem dependência extra |

## Estrutura

```
├── main.py               # abre o aplicativo
├── requirements.txt      # dependências com versões fixas
├── facial/               # código do app
│   ├── api.py            # funções Python chamadas pela interface
│   ├── face_engine.py    # carrega o InsightFace e extrai o embedding
│   ├── matching.py       # salva, compara e remove embeddings
│   ├── quality.py        # avalia a qualidade da imagem do rosto
│   ├── historico.py      # histórico de identificações em CSV
│   ├── dpapi.py          # cifra o banco com a conta do Windows
│   └── janela.py         # ajustes da janela nativa
├── static/               # interface (index.html, app.js, style.css)
├── scripts/              # cadastro e identificação por linha de comando
└── tests/                # testes automatizados
```

## Como rodar

Requisitos: Windows 10 ou 11, Python 3.14 e uma webcam (ou fotos para testar).

```
pip install -r requirements.txt
python main.py
```

Na primeira execução, o InsightFace baixa o modelo `buffalo_sc` (precisa de internet só nessa vez).

Linha de comando, a partir da pasta do projeto:

```
python -m scripts.enroll --name "Fulano" --image caminho/para/foto.jpg
python -m scripts.enroll --remove "Fulano"
python -m scripts.recognize --webcam
```

## Testes

```
python -m tests.test_matching
```

Os testes usam vetores sintéticos (sem rostos reais) e cobrem: reconhecimento da mesma pessoa, rejeição de desconhecidos, soma de capturas, recusa de nome repetido, recusa de rosto diferente no mesmo cadastro, recusa de foto ruim, cadastros simultâneos, gravação via arquivo temporário, criptografia do banco, migração do formato antigo e exclusão do histórico ao remover uma pessoa.

## Limitações e próximos passos

- **Não há prova de vida:** o app não distingue uma pessoa de uma foto dela diante da câmera. Por isso, não deve controlar acesso sozinho.
- O limiar de similaridade (`0.45`) é um ponto de partida e precisa ser calibrado com fotos reais antes de uso em produção.
- As telas de **Configurações** e **Relatórios** estão em construção.
- Para uso real, falta registrar o consentimento de cada pessoa e definir um prazo de retenção do histórico.
- A criptografia usa a DPAPI, então o app é feito para Windows. O banco só abre na mesma conta do Windows em que foi criado.

## Privacidade

Nenhum dado pessoal vai para o repositório: `db/`, `logs/` e `test_images/` estão no `.gitignore`. Quem clonar o projeto começa com o banco vazio.

## Autoria

Desenvolvido por [Nathália Ferreira](https://github.com/nathalia0ferreira).
