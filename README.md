# Protótipo — Reconhecimento facial pelo sistema (prova de conceito)

Protótipo standalone que demonstra a ideia central da proposta: **a webcam
serve só para capturar a imagem; quem detecta o rosto, gera o "template"
(embedding) e faz a identificação é o software, não um leitor facial
dedicado.**

Este código é 100% independente de qualquer sistema de gestão. Não se
conecta a nenhum, nem usa biblioteca, banco de dados, tela ou credencial
de terceiros.
Roda em qualquer máquina com Python e uma webcam (ou até sem webcam, usando
fotos de teste).

## O que ele prova

- Que é possível detectar um rosto e gerar um embedding usando só uma
  biblioteca aberta (InsightFace, implementação de referência do ArcFace —
  o mesmo modelo citado na seção 8.3 da proposta) rodando em CPU comum,
  sem GPU — coerente com os requisitos de hardware da seção 7 da
  proposta.
- Que a identificação (busca 1:N por similaridade de cosseno entre
  embeddings) funciona com um "banco" simples — aqui um arquivo JSON local,
  que no sistema real seria uma tabela PostgreSQL com a extensão pgvector
  (seção 4 da proposta).
- Que cadastro, remoção e identificação têm efeito imediato num banco
  único — reforçando o benefício da seção 6 ("Atualizações e exclusões de
  cadastro facial têm efeito imediato, pois o banco é único").
- Quanto tempo, em milissegundos, cada etapa leva numa máquina comum — para
  confrontar com a meta de latência da seção 8.4 (p95 < 800ms).

## O que ele NÃO faz

- Não envia nenhum comando para catraca, placa ou leitor facial.
- Não acessa nenhum banco de dados real de alunos.
- Não é o código de produção — é uma prova de conceito para validar a
  arquitetura antes de qualquer decisão de implementação.

## Estrutura

```
Facial/
├── main.py               # abre o aplicativo com janela (cadastrar/remover/identificar)
├── abrir.bat             # atalho: dois cliques abrem o app (Windows)
├── requirements.txt      # dependências com versões fixas
├── facial/               # código do app
│   ├── api.py            # funções Python chamadas pela interface
│   ├── face_engine.py    # carrega o InsightFace e extrai o embedding de um rosto
│   ├── matching.py       # salva/compara/remove embeddings (equivalente ao pgvector)
│   ├── quality.py        # avalia iluminação, enquadramento, nitidez e ângulo do rosto
│   ├── historico.py      # grava o histórico de identificações em CSV
│   ├── dpapi.py          # cifra o banco com a criptografia da conta do Windows
│   └── janela.py         # centraliza a janela e pinta a barra de título
├── static/               # interface do app (index.html, app.js, style.css)
├── scripts/
│   ├── enroll.py         # cadastra ou remove um rosto por linha de comando
│   └── recognize.py      # identifica um rosto por linha de comando e mede o tempo
├── tests/
│   └── test_matching.py  # testa a lógica de comparação com dados sintéticos
├── db/templates.json     # "banco" local, cifrado, gerado ao cadastrar (fora do git)
└── logs/identificacoes.csv  # histórico de identificações (fora do git)
```

## Histórico de identificações (para estudo/calibração)

Toda vez que o app identifica alguém pela webcam (contínuo, a cada ~1,5s) ou
por foto, uma linha é adicionada em `logs/identificacoes.csv`. Ao remover
uma pessoa, as linhas dela são apagadas do histórico. Colunas:

| coluna | significado |
| --- | --- |
| `timestamp` | data/hora da tentativa |
| `origem` | `webcam` ou `foto` |
| `resultado` | `identificado`, `nao_identificado` ou `sem_rosto` |
| `nome` | pessoa identificada (vazio se não identificado/sem rosto) |
| `similaridade` | melhor similaridade de cosseno encontrada (vazio se sem rosto) |
| `limiar` | o `DEFAULT_THRESHOLD` usado na comparação, para referência |
| `faces_detectadas` | quantos rostos havia na cena |
| `tempo_ms` | tempo total da identificação, em milissegundos |

Esse arquivo é um CSV simples — abre direto no Excel/Google Sheets para
analisar, por exemplo: distribuição de similaridade por pessoa (para
calibrar o limiar da seção 8.3 da proposta), taxa de falso negativo, ou
tempo médio de identificação frente à meta de latência (seção 8.4, p95 <
800ms).

O arquivo fica em `logs/identificacoes.csv`, dentro da pasta do protótipo.

## Privacidade (LGPD)

Embeddings faciais são dado biométrico, ou seja, dado pessoal sensível
(LGPD, art. 5º, II, e art. 11). Por isso:

- `db/templates.json` é gravado **cifrado** com a DPAPI do Windows, amarrada
  à conta do usuário. Não existe arquivo de chave. Consequência: o banco só
  abre na mesma conta do Windows, no mesmo PC. Copiar a pasta para outro
  computador não leva os cadastros junto. Um banco antigo em JSON puro é
  cifrado automaticamente na primeira abertura.
- Remover uma pessoa apaga o cadastro **e** as linhas dela no histórico.
- `db/`, `logs/` e `test_images/` estão no `.gitignore`: dados reais nunca
  devem ir para o repositório. Quem clonar começa com o banco vazio.
- Ainda falta, para uso real: registro de consentimento de cada pessoa e
  definição formal de prazo de retenção do histórico.

## Se o app não identifica ninguém pela webcam

1. **Confira a barra de status** (rodapé da janela): "Modelo" precisa
   mostrar `InsightFace buffalo_sc (CPU)` (não "carregando..." nem "erro"),
   e "Webcam" precisa mostrar `ativa`.
2. **Escolha a câmera certa.** Em PCs com mais de uma câmera (webcam
   interna do notebook + webcam USB, por exemplo), o app pode abrir a
   câmera errada. Use o menu **"Câmera"** acima do vídeo para escolher
   entre as câmeras detectadas, ou clique em **"Atualizar lista"** para
   procurar de novo. Se você trocar de câmera enquanto a identificação
   está rodando, ela reinicia automaticamente já na câmera escolhida.
3. **Confira o painel de diagnóstico** abaixo do vídeo: se "Status" ficar
   sempre em "Nenhum rosto detectado", o problema é a captura em si
   (ângulo, iluminação, câmera errada) — não o reconhecimento. Se aparecer
   "NÃO IDENTIFICADO" com uma similaridade baixa, é a etapa seguinte: o
   rosto está sendo detectado, mas não bate com ninguém cadastrado (pode
   ser que a pessoa não esteja cadastrada, ou o cadastro tenha sido feito
   com iluminação/ângulo muito diferente do teste).
4. Tem pelo menos uma pessoa em **"Pessoas cadastradas"**? Sem cadastro,
   não há com o que comparar.

## Como rodar

1. Instalar as dependências (Python 3.9+):

   ```
   pip install -r requirements.txt
   ```

2. **Opção recomendada — aplicativo com janela**, sem usar linha de comando:

   - Dando dois cliques em `abrir.bat` (Windows) — ele confere o Python,
     limpa cache antigo, instala o que faltar e já abre o app; ou
   - Rodando `python main.py` diretamente.

   Abre um programa com preview da webcam, botões para cadastrar (pela
   webcam ou por uma foto), **remover** uma pessoa já cadastrada (seleciona
   na lista e clica em "Remover selecionado(a)", com confirmação) e
   identificar (contínuo pela webcam, ou por foto). Durante a identificação,
   uma caixa é desenhada ao redor do rosto detectado (verde = identificado,
   vermelho = não identificado), e um painel de diagnóstico abaixo do vídeo
   mostra Status, Nome, Similaridade, Limiar, Faces detectadas e Tempo de
   cada identificação — útil para acompanhar o comportamento do modelo.
   A barra inferior mostra Modelo, Webcam, Resolução, FPS e quantas pessoas
   estão no banco. Não há ícones/emoji na interface — só texto e cor.

   O título da janela mostra a versão do app (ex.: `[v8 ...]`) — use isso
   para confirmar que está rodando a versão mais recente, caso exista mais
   de uma cópia desta pasta no computador.

3. **Opção alternativa — linha de comando**, útil para automatizar testes:
   (rode a partir da pasta raiz do projeto, onde fica o `main.py`)

   ```
   python -m scripts.enroll --name "Fulano" --image caminho/para/foto.jpg
   # ou, usando a webcam:
   python -m scripts.enroll --name "Fulano" --webcam

   # remover um cadastro:
   python -m scripts.enroll --remove "Fulano"

   python -m scripts.recognize --image caminho/para/foto_teste.jpg
   # ou, identificação contínua pela webcam:
   python -m scripts.recognize --webcam
   ```

Na primeira execução (tanto pelo app quanto pelos scripts), o
InsightFace baixa automaticamente o modelo `buffalo_sc` (pack leve, ~poucos
MB, escolhido por rodar bem em CPU) — é necessário ter internet nesse
primeiro momento. Depois disso, o modelo fica em cache local e as próximas
execuções não precisam mais baixar nada.

## Se as mudanças não parecerem aparecer

- Confirme, no título da janela do app, se a versão bate com a mais
  recente informada.
- Se você tiver mais de uma cópia desta pasta no computador, garanta que
  está abrindo o `abrir.bat`/`main.py` da cópia certa.
- O `abrir.bat` já apaga automaticamente a pasta `__pycache__` (bytecode
  Python compilado) antes de rodar, para nunca executar uma versão antiga
  em cache. Se estiver rodando `python main.py` manualmente e algo parecer
  desatualizado, apague a pasta `__pycache__` manualmente e tente de novo.

## O que já foi validado (e onde)

- **Lógica de cadastro/remoção/comparação de embeddings** (`facial/matching.py`):
  testada com vetores sintéticos em `tests/test_matching.py` — confirma que uma
  nova captura da mesma pessoa é reconhecida, que uma pessoa desconhecida
  não bate com ninguém, que novas capturas de uma pessoa se somam às
  anteriores, que um cadastro novo com nome já existente é recusado, que
  cadastros simultâneos não se perdem, e que remover uma pessoa a tira do banco e de futuras buscas.
  Rodar da raiz do projeto com `python -m tests.test_matching`.
- **Correção sintática de todo o código** (`main.py`, `facial/`, `scripts/`, `tests/`): verificada com `python -m py_compile`.
- **Detecção de rosto + geração de embedding real (InsightFace) + captura
  por webcam**: essa parte depende do download do modelo pré-treinado na
  primeira execução, o que exige uma máquina com acesso normal à internet
  (num PC de academia comum isso funciona sem problema). Não foi possível
  validar esse passo especificamente no ambiente usado para preparar este
  protótipo, que tem acesso à internet restrito. Recomenda-se rodar o
  aplicativo numa máquina qualquer, com internet, antes da apresentação da
  proposta, para confirmar os tempos reais de ponta a ponta.

## Calibração do limiar

`matching.py` usa `DEFAULT_THRESHOLD = 0.45` como ponto de partida. Esse
valor precisa ser calibrado com fotos reais (mesma pessoa em ângulos/luzes
diferentes vs. pessoas diferentes) antes de qualquer uso além deste
protótipo — ponto já sinalizado na seção 8.3 da proposta.
