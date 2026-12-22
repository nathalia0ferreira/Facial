/*
 * app.js — toda a interatividade da interface (HTML/CSS/JS) que roda dentro
 * da janela pywebview. A câmera é acessada diretamente pelo navegador
 * embutido (getUserMedia) — os frames capturados são enviados como JPEG em
 * base64 para o Python (api.py) via `pywebview.api.*`, que faz a análise
 * (detecção, qualidade, comparação) e devolve o resultado.
 *
 * A lógica de reconhecimento em si não está aqui — está em face_engine.py /
 * matching.py / quality.py, sem alterações. Este arquivo só orquestra a
 * interface e decide quando chamar cada método da API.
 */

const ANALYSIS_INTERVAL_MS = 350;
const IDENTIFY_INTERVAL_MS = 1200;
const CAPTURE_COOLDOWN_MS = 1000;
const WIZARD_REQUIRED = 5;
const CATEGORIAS = ["Aluno", "Funcionário", "Visitante"];

const TAB_CARDS = {
  identificacao: ["identificacaoCard", "logCard"],
  cadastros: ["cadastroCard", "pessoasCard"],
  logs: ["logCard"],
};
const TABS_WITH_VIDEO = new Set(["identificacao", "cadastros"]);
const ALL_CARD_IDS = ["cadastroCard", "identificacaoCard", "pessoasCard", "logCard"];

const state = {
  page: "identificacao",
  mode: null, // null | "wizard_captura" | "identificacao" | "add_capture"
  photoMode: false, // true enquanto uma foto (identificar/cadastrar por foto) está exibida no lugar do vídeo
  running: false,
  stream: null,
  selectedDeviceId: null,
  cameraOptions: [],
  wizard: null, // {data:{nome,matricula,categoria}, captures:[{embedding, thumb}]}
  addCaptureTarget: null,
  people: [],
  peopleSearch: "",
  peopleFilter: "Todos",
  logs: [],
  logExpanded: false,
  lastCaptureTime: 0,
  lastIdentifyTime: 0,
  lastIdentColor: null, // cor do quadro do rosto durante a identificação (verde/vermelho)
  fps: { count: 0, last: Date.now() },
};

function $(id) { return document.getElementById(id); }

function escapeHtml(str) {
  return String(str ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

// ============================================================
// Inicialização
// ============================================================
document.addEventListener("DOMContentLoaded", () => {
  wireNav();
  wireTitlebar();
  $("cameraSelect").addEventListener("click", toggleCameraMenu);
  wireIdentificacao();
  wirePeopleControls();
  $("logExpandLink").addEventListener("click", (e) => {
    e.preventDefault();
    state.logExpanded = !state.logExpanded;
    renderLogList();
  });
  window.addEventListener("resize", () => fitMediaSize(state.photoMode ? $("photoPreview") : $("video")));
  $("photoPreviewClose").addEventListener("click", exitPhotoPreview);
  renderCadastroIdle();
  goToPage("identificacao"); // já dispara setupCamera(), pois esta aba precisa de vídeo
});

window.addEventListener("pywebviewready", async () => {
  // Os intervalos vêm primeiro: antes, uma falha em qualquer refresh inicial
  // (ex.: CSV de log travado) impedia a análise da câmera de começar.
  setInterval(analysisTick, ANALYSIS_INTERVAL_MS);
  // Falha do refresh periódico vai só para o console: com toast, um erro
  // persistente repetiria o aviso a cada 4 s e esconderia os demais.
  setInterval(() => refreshState().catch((err) => console.error("[app] refreshState:", err)), 4000);
  $("retryModelBtn").addEventListener("click", retryModel);
  for (const refresh of [refreshState, refreshPeople, refreshLogs]) {
    try {
      await refresh();
    } catch (err) {
      reportError(`falha ao carregar dados iniciais (${refresh.name})`, err);
    }
  }
});

// Rede de segurança: qualquer chamada ao Python que falhe sem tratamento
// local vira um aviso na tela, em vez de deixar a interface parada em silêncio.
window.addEventListener("unhandledrejection", (event) => {
  reportError("erro inesperado", event.reason);
});

function reportError(context, err) {
  console.error(`[app] ${context}:`, err);
  const detail = (err && err.message) || String(err || "");
  toast(`Erro: ${context}${detail ? " (" + detail + ")" : ""}`);
}

// ============================================================
// Barra de título customizada (janela frameless — sem botões nativos)
// ============================================================
function wireTitlebar() {
  const btnMin = $("btnMinimize");
  const btnMax = $("btnMaximize");
  const btnClose = $("btnClose");
  if (!btnMin || !btnMax || !btnClose) {
    console.error("[titlebar] botão(ões) não encontrado(s) no DOM — verifique os IDs em index.html.");
    return;
  }
  btnMin.addEventListener("click", () => callWindowApi("window_minimize"));
  btnMax.addEventListener("click", () => callWindowApi("window_toggle_maximize"));
  btnClose.addEventListener("click", () => callWindowApi("window_close"));
}

async function callWindowApi(method) {
  if (!window.pywebview || !window.pywebview.api) {
    console.error(`[titlebar] window.pywebview.api ainda não está pronto (chamando ${method}).`);
    toast("Janela ainda inicializando, tente novamente em instantes.");
    return;
  }
  if (typeof window.pywebview.api[method] !== "function") {
    console.error(`[titlebar] método ${method} não existe em pywebview.api.`);
    toast(`Erro: método ${method} indisponível.`);
    return;
  }
  try {
    await window.pywebview.api[method]();
  } catch (err) {
    console.error(`[titlebar] erro ao chamar ${method}:`, err);
    toast(`Erro ao executar ${method}: ${err}`);
  }
}

// ============================================================
// Navegação (sidebar / abas)
// ============================================================
function wireNav() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => goToPage(btn.dataset.page));
  });
}

function goToPage(page) {
  if (state.photoMode) exitPhotoPreview();
  state.page = page;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.page === page);
  });
  document.querySelectorAll(".page").forEach((el) => el.classList.add("hidden"));
  const targetId = TABS_WITH_VIDEO.has(page) || page === "logs" ? "page-captura" : `page-${page}`;
  $(targetId).classList.remove("hidden");

  const needsVideo = TABS_WITH_VIDEO.has(page);
  $("videoCard").classList.toggle("hidden", !needsVideo);
  $("rightCol").style.width = needsVideo ? "380px" : "100%";
  $("instructionsPanel").classList.toggle("hidden", page !== "cadastros");

  ALL_CARD_IDS.forEach((id) => $(id).classList.add("hidden"));
  (TAB_CARDS[page] || []).forEach((id) => $(id).classList.remove("hidden"));

  // Identificação só roda na própria aba: antes seguia ativa (e gravando no
  // log) escondida em Cadastros, e bloqueava o botão de cadastrar.
  if (state.mode === "identificacao" && page !== "identificacao") identStop();

  if (!needsVideo) {
    if (state.mode) cancelActiveFlow();
    stopStream();
  } else if (!state.running) {
    setupCamera();
  }
}

function cancelActiveFlow() {
  state.mode = null;
  state.wizard = null;
  state.addCaptureTarget = null;
  if (state.photoMode) exitPhotoPreview();
  identStop();
  renderCadastroIdle();
  $("capturasRow").classList.add("hidden");
  $("instructionsPanel").classList.remove("hidden");
  setHint("Aguardando ação.");
}

// ============================================================
// Câmera (getUserMedia — nomes reais via enumerateDevices)
// ============================================================
// Cada pedido de câmera ganha um número; stopStream() e pedidos mais novos
// invalidam os anteriores. Sem isso, trocar de aba enquanto o getUserMedia
// ainda não respondeu abria um segundo stream que nunca era fechado.
let cameraRequestId = 0;

async function setupCamera() {
  const requestId = ++cameraRequestId;
  try {
    const constraints = state.selectedDeviceId
      ? { video: { deviceId: { exact: state.selectedDeviceId } } }
      : { video: true };
    const stream = await navigator.mediaDevices.getUserMedia(constraints);
    if (requestId !== cameraRequestId || !TABS_WITH_VIDEO.has(state.page)) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    attachStream(stream);
    await populateCameraList();
  } catch (err) {
    $("videoPlaceholder").classList.remove("hidden");
    $("videoPlaceholder").textContent = "Não foi possível acessar a câmera: " + err.message;
    updateConnIndicator(false);
  }
}

function attachStream(stream) {
  state.stream = stream;
  state.running = true;
  const track = stream.getVideoTracks()[0];
  state.selectedDeviceId = track.getSettings().deviceId || state.selectedDeviceId;
  const video = $("video");
  video.srcObject = stream;
  video.addEventListener("loadedmetadata", fitVideoSize, { once: true });
  $("videoPlaceholder").classList.add("hidden");
  const settings = track.getSettings();
  $("statusRes").textContent = `Resolução: ${settings.width || "—"}x${settings.height || "—"}`;
  $("statusCamera").textContent = `Câmera: ${track.label || "ativa"}`;
  updateConnIndicator(true);
}

async function populateCameraList() {
  const devices = await navigator.mediaDevices.enumerateDevices();
  const cams = devices.filter((d) => d.kind === "videoinput");
  state.cameraOptions = cams;
  const menu = $("cameraSelectMenu");
  menu.innerHTML = "";
  cams.forEach((cam, i) => {
    const btn = document.createElement("button");
    btn.textContent = cam.label || `Câmera ${i + 1}`;
    if (cam.deviceId === state.selectedDeviceId) btn.classList.add("active");
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      closeCameraMenu();
      if (cam.deviceId !== state.selectedDeviceId) switchCamera(cam.deviceId);
    });
    menu.appendChild(btn);
  });
  updateCameraLabel();
}

function updateCameraLabel() {
  const current = (state.cameraOptions || []).find((c) => c.deviceId === state.selectedDeviceId);
  $("cameraSelectLabel").textContent = current
    ? (current.label || "Câmera")
    : ((state.cameraOptions || []).length ? "Selecione a câmera" : "Nenhuma câmera encontrada");
}

function toggleCameraMenu(e) {
  e.stopPropagation();
  const menu = $("cameraSelectMenu");
  const wasHidden = menu.classList.contains("hidden");
  closeCameraMenu();
  if (wasHidden) {
    menu.classList.remove("hidden");
    setTimeout(() => document.addEventListener("click", closeCameraMenu, { once: true }), 0);
  }
}

function closeCameraMenu() {
  $("cameraSelectMenu").classList.add("hidden");
}

async function switchCamera(deviceId) {
  state.selectedDeviceId = deviceId;
  // Fora das abas com vídeo (ex.: Configurações) só guarda a escolha; a
  // câmera abre na próxima aba que precisar dela.
  if (!TABS_WITH_VIDEO.has(state.page)) {
    populateCameraList();
    return;
  }
  stopStream();
  await setupCamera();
}

function stopStream() {
  cameraRequestId++; // descarta um getUserMedia ainda pendente
  if (state.stream) {
    state.stream.getTracks().forEach((t) => t.stop());
  }
  state.stream = null;
  state.running = false;
  $("video").srcObject = null;
  $("videoPlaceholder").classList.remove("hidden");
  resetQualityPanel();
  const overlay = $("overlay");
  overlay.getContext("2d").clearRect(0, 0, overlay.width, overlay.height);
  $("faceChip").classList.add("hidden");
  updateConnIndicator(false);
}

function fitVideoSize() { fitMediaSize($("video")); }

// Dimensiona o elemento de mídia (video OU a foto do "identificar por foto")
// e o canvas de overlay junto, preservando o aspect ratio dentro do container —
// mesma lógica pro vídeo ao vivo e pra uma foto estática.
function fitMediaSize(el) {
  const overlay = $("overlay");
  const container = document.querySelector(".video-display");
  const iw = el.videoWidth || el.naturalWidth;
  const ih = el.videoHeight || el.naturalHeight;
  if (!iw || !container) return;
  const cw = container.clientWidth, ch = container.clientHeight;
  const aspect = iw / ih;
  let w = cw, h = cw / aspect;
  if (h > ch) { h = ch; w = ch * aspect; }
  [el, overlay].forEach((node) => {
    node.style.width = w + "px";
    node.style.height = h + "px";
    node.style.left = ((cw - w) / 2) + "px";
    node.style.top = ((ch - h) / 2) + "px";
  });
}

function updateConnIndicator(connected) {
  $("connDot").classList.toggle("on", connected);
  $("connText").textContent = connected ? "Conectado" : "Desconectado";
  $("sidebarDot").classList.toggle("on", connected);
  $("sidebarStatusText").textContent = connected ? "Câmera ativa" : "Câmera inativa";
}

// ============================================================
// Loop de análise (qualidade / identificação / capturas)
// ============================================================
function grabFrame() {
  const video = $("video");
  if (!video.videoWidth) return null;
  const canvas = $("captureCanvas");
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.85);
}

function countFrame() {
  const c = state.fps;
  c.count++;
  const now = Date.now();
  if (now - c.last >= 1000) {
    $("statusFps").textContent = `FPS: ${c.count}`;
    c.count = 0;
    c.last = now;
  }
}

// A análise na CPU costuma passar de ANALYSIS_INTERVAL_MS; sem esta trava os
// ticks se sobrepunham, empilhando chamadas no Python e podendo gravar uma
// captura avulsa duas vezes.
let analysisBusy = false;

async function analysisTick() {
  if (analysisBusy) return;
  analysisBusy = true;
  try {
    await runAnalysis();
  } catch (err) {
    console.error("[análise] falha ao analisar o frame:", err);
  } finally {
    analysisBusy = false;
  }
}

async function runAnalysis() {
  if (!state.running || !window.pywebview) return;
  if (state.photoMode) return; // uma foto estática está sendo exibida — não sobrescrever com o loop da câmera
  const dataUrl = grabFrame();
  if (!dataUrl) return;
  countFrame();

  if (state.mode === "wizard_captura") {
    const res = await pywebview.api.wizard_capture(dataUrl);
    handleWizardTick(res);
  } else if (state.mode === "add_capture") {
    const res = await pywebview.api.wizard_capture(dataUrl);
    await handleAddCaptureTick(res, dataUrl);
  } else {
    const res = await pywebview.api.preview_quality(dataUrl);
    if (res.erro) return;
    updateQualityPanel(res.quality);
    if (state.mode === "identificacao") {
      drawOverlay(res.bbox, state.lastIdentColor || COLOR_NEUTRAL);
      const now = Date.now();
      if (now - state.lastIdentifyTime >= IDENTIFY_INTERVAL_MS) {
        state.lastIdentifyTime = now;
        const idRes = await pywebview.api.identify(dataUrl, "webcam");
        applyIdentificationResult(idRes);
      }
    } else {
      const aprovado = res.quality && res.quality.aprovado;
      drawOverlay(res.bbox, aprovado ? COLOR_GOOD : COLOR_WARN);
    }
  }
}

const COLOR_GOOD = "#22c55e";
const COLOR_BAD = "#ef4444";
const COLOR_WARN = "#f59e0b";
const COLOR_NEUTRAL = "#2563eb";

function drawOverlay(bbox, color, source) {
  const src = source || $("video");
  const overlay = $("overlay");
  const w = overlay.clientWidth, h = overlay.clientHeight;
  $("faceChip").classList.toggle("hidden", !bbox);
  if (!w || !h) return;
  overlay.width = w;
  overlay.height = h;
  const ctx = overlay.getContext("2d");
  ctx.clearRect(0, 0, w, h);
  const srcW = src.videoWidth || src.naturalWidth;
  const srcH = src.videoHeight || src.naturalHeight;
  if (!bbox || !srcW) return;
  const scaleX = w / srcW;
  const scaleY = h / srcH;
  const [x1, y1, x2, y2] = bbox;
  const rx = x1 * scaleX, ry = y1 * scaleY;
  const rw = (x2 - x1) * scaleX, rh = (y2 - y1) * scaleY;
  ctx.strokeStyle = color || COLOR_WARN;
  ctx.lineWidth = 3;
  drawRoundedRectPath(ctx, rx, ry, rw, rh, 14);
  ctx.stroke();
}

function drawRoundedRectPath(ctx, x, y, w, h, r) {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function updateQualityPanel(q) {
  if (!q) return;
  const GOOD = new Set(["Boa", "OK", "Ideal", "Frontal"]);
  const REGULAR = new Set(["Regular"]);
  const map = { iluminacao: "qIlum", enquadramento: "qEnquad", nitidez: "qNitidez", tamanho: "qTamanho", angulo: "qAngulo" };
  Object.entries(map).forEach(([key, id]) => {
    const pair = q[key] || ["—"];
    const label = pair[0];
    const el = $(id);
    el.textContent = label;
    el.className = "";
    if (GOOD.has(label)) el.classList.add("good");
    else if (REGULAR.has(label)) el.classList.add("regular");
    else if (label !== "—") el.classList.add("bad");
  });
}

function resetQualityPanel() {
  ["qIlum", "qEnquad", "qNitidez", "qTamanho", "qAngulo"].forEach((id) => {
    $(id).textContent = "—";
    $(id).className = "";
  });
}

function setHint(text, kind = "info") {
  const el = $("hintBar");
  el.textContent = text;
  el.className = "hint-bar" + (kind !== "info" ? " " + kind : "");
}

// ============================================================
// Cadastro guiado (wizard: Dados → Captura → Revisão → Confirmar)
// ============================================================
function stepperHtml(currentIndex) {
  const steps = ["Dados", "Captura", "Revisão"];
  return "<div class=\"stepper\">" + steps.map((label, i) => {
    const circleClass = i <= currentIndex ? "active" : "";
    const labelClass = i === currentIndex ? "current" : "";
    const line = i < steps.length - 1 ? '<div class="step-line"></div>' : "";
    return `<div class="step-circle ${circleClass}">${i + 1}</div>` +
      `<div class="step-label ${labelClass}">${label}</div>${line}`;
  }).join("") + "</div>";
}

function renderCadastroIdle() {
  const body = $("cadastroBody");
  body.innerHTML = `
    <button class="btn btn-primary btn-block" id="wizardStartBtn">Cadastrar pessoa</button>
    <a href="#" class="link small" id="enrollByPhotoLink" style="display:block;margin-top:8px;">ou cadastrar por foto...</a>
  `;
  $("wizardStartBtn").addEventListener("click", wizardStart);
  $("enrollByPhotoLink").addEventListener("click", (e) => { e.preventDefault(); enrollFromPhotoFlow(); });
}

function wizardStart() {
  if (state.mode) { toast("Finalize a ação atual antes de iniciar um cadastro."); return; }
  if (state.photoMode) exitPhotoPreview();
  state.wizard = { data: { nome: "", matricula: "", categoria: CATEGORIAS[0] }, captures: [] };
  renderCadastroDados();
}

function wizardCancel() {
  state.wizard = null;
  state.mode = null;
  $("capturasRow").classList.add("hidden");
  $("instructionsPanel").classList.remove("hidden");
  setHint("Aguardando ação.");
  renderCadastroIdle();
}

function renderCadastroDados() {
  const w = state.wizard;
  $("cadastroBody").innerHTML = stepperHtml(0) + `
    <div class="field"><label>Nome completo</label><input type="text" id="wizNome" value="${escapeHtml(w.data.nome)}" /></div>
    <div class="field"><label>Matrícula (opcional)</label><input type="text" id="wizMatricula" value="${escapeHtml(w.data.matricula)}" /></div>
    <div class="field"><label>Categoria</label>
      <select id="wizCategoria">${CATEGORIAS.map((c) => `<option value="${c}" ${c === w.data.categoria ? "selected" : ""}>${c}</option>`).join("")}</select>
    </div>
    <div class="btn-row">
      <button class="btn btn-secondary" id="wizCancelBtn">Cancelar</button>
      <button class="btn btn-primary" id="wizNextBtn">Próximo →</button>
    </div>
  `;
  $("wizCancelBtn").addEventListener("click", wizardCancel);
  $("wizNextBtn").addEventListener("click", () => {
    const nome = $("wizNome").value.trim();
    if (!nome) { toast("Informe o nome da pessoa."); return; }
    w.data.nome = nome;
    w.data.matricula = $("wizMatricula").value.trim();
    w.data.categoria = $("wizCategoria").value;
    renderCadastroCaptura();
  });
}

function renderCadastroCaptura() {
  const w = state.wizard;
  $("cadastroBody").innerHTML = stepperHtml(1) + `
    <p class="muted small">Posicione o rosto na câmera. As capturas são feitas automaticamente
    quando a qualidade estiver boa.</p>
    <button class="btn btn-primary btn-block" id="wizContinueBtn" ${w.captures.length < WIZARD_REQUIRED ? "disabled" : ""}>Continuar para revisão →</button>
    <button class="btn btn-secondary btn-block" id="wizCancel2Btn" style="margin-top:8px;">Cancelar cadastro</button>
  `;
  $("wizCancel2Btn").addEventListener("click", wizardCancel);
  $("wizContinueBtn").addEventListener("click", renderCadastroRevisao);
  $("instructionsPanel").classList.add("hidden");
  $("capturasRow").classList.remove("hidden");
  refreshCapturasRow();
  state.mode = "wizard_captura";
  state.lastCaptureTime = 0;
  setHint("Aguardando rosto...", "info");
}

function refreshCapturasRow() {
  const w = state.wizard;
  const count = w ? w.captures.length : 0;
  $("capturasTitle").textContent = `Capturas (${count}/${WIZARD_REQUIRED})`;
  const slots = $("capturasSlots");
  slots.innerHTML = "";
  for (let i = 0; i < WIZARD_REQUIRED; i++) {
    const div = document.createElement("div");
    div.className = "capture-slot";
    if (w && i < count) {
      div.innerHTML = `<img src="${w.captures[i].thumb}" /><span class="ok-badge">OK</span>`;
    } else {
      div.textContent = "+";
    }
    slots.appendChild(div);
  }
}

function handleWizardTick(res) {
  if (res.erro) return;
  updateQualityPanel(res.quality);
  drawOverlay(res.bbox, res.aprovado ? COLOR_GOOD : COLOR_WARN);
  if (!res.aprovado) {
    setHint("Ajuste a posição / iluminação do rosto.", "warn");
    return;
  }
  const now = Date.now();
  if (now - state.lastCaptureTime < CAPTURE_COOLDOWN_MS) return;
  const w = state.wizard;
  if (!w || w.captures.length >= WIZARD_REQUIRED) return;
  state.lastCaptureTime = now;
  w.captures.push({ embedding: res.embedding, thumb: res.thumb });
  refreshCapturasRow();
  setHint(`Captura ${w.captures.length}/${WIZARD_REQUIRED} registrada.`, "success");
  if (w.captures.length >= WIZARD_REQUIRED) {
    const btn = $("wizContinueBtn");
    if (btn) btn.disabled = false;
  }
}

function renderCadastroRevisao() {
  state.mode = null;
  const w = state.wizard;
  const thumbsHtml = w.captures.map((c) => `<div class="capture-slot"><img src="${c.thumb}"/></div>`).join("");
  $("cadastroBody").innerHTML = stepperHtml(2) + `
    <div class="field"><strong>${escapeHtml(w.data.nome)}</strong></div>
    <div class="muted small">${w.data.matricula ? "Matrícula: " + escapeHtml(w.data.matricula) + " · " : ""}${escapeHtml(w.data.categoria)}</div>
    <div class="capturas-slots" style="margin-top:10px;">${thumbsHtml}</div>
    <div class="btn-row">
      <button class="btn btn-secondary" id="wizBackBtn">← Voltar</button>
      <button class="btn btn-primary" id="wizConfirmBtn">Confirmar cadastro</button>
    </div>
  `;
  $("wizBackBtn").addEventListener("click", renderCadastroCaptura);
  $("wizConfirmBtn").addEventListener("click", wizardConfirm);
  $("capturasRow").classList.add("hidden");
}

const ENROLL_ERRORS = {
  nome_existente: "já existe uma pessoa com esse nome. Use outro nome ou adicione capturas à pessoa existente.",
};

async function wizardConfirm() {
  const w = state.wizard;
  const embeddings = w.captures.map((c) => c.embedding);
  const btn = $("wizConfirmBtn");
  btn.disabled = true; // evita cadastro duplicado por clique duplo
  let res;
  try {
    res = await pywebview.api.enroll_person(w.data.nome, w.data.matricula, w.data.categoria, embeddings);
  } catch (err) {
    console.error("[cadastro] falha em enroll_person:", err);
    res = { ok: false, erro: "erro_interno" };
  }
  if (!res.ok) {
    btn.disabled = false;
    toast("Não foi possível cadastrar: " + (ENROLL_ERRORS[res.erro] || res.erro || ""));
    return;
  }
  toast(`${w.data.nome} cadastrado(a) com sucesso.`);
  state.wizard = null;
  state.mode = null;
  $("instructionsPanel").classList.remove("hidden");
  setHint("Aguardando ação.");
  renderCadastroIdle();
  await refreshPeople();
  await refreshState();
}

function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function enrollFromPhotoFlow() {
  const name = prompt("Nome da pessoa:");
  if (!name) return;
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/*";
  input.onchange = async () => {
    const file = input.files[0];
    if (!file) return;
    const dataUrl = await fileToDataUrl(file);
    const res = await pywebview.api.enroll_from_photo(name, "", "", dataUrl);
    if (res.ok) {
      toast(`${name} cadastrado(a) com sucesso.`);
      await refreshPeople();
      await refreshState();
    } else {
      toast("Falha ao cadastrar: " + (ENROLL_ERRORS[res.erro] || res.erro || ""));
    }
  };
  input.click();
}

// ============================================================
// Identificação rápida
// ============================================================
function wireIdentificacao() {
  $("identBtn").addEventListener("click", toggleIdentificacao);
  $("identByPhotoLink").addEventListener("click", (e) => { e.preventDefault(); identifyByPhotoFlow(); });
}

function toggleIdentificacao() {
  if (state.mode === "identificacao") {
    identStop();
    setHint("Aguardando ação.");
    return;
  }
  if (state.mode) { toast("Finalize a ação atual antes de identificar."); return; }
  if (state.photoMode) exitPhotoPreview();
  state.mode = "identificacao";
  state.lastIdentifyTime = 0;
  state.lastIdentColor = null;
  const btn = $("identBtn");
  btn.textContent = "Parar identificação";
  btn.className = "btn btn-warning btn-block";
  $("identStatus").textContent = "Identificação ativa";
  setHint("Aguardando rosto para identificar...", "info");
}

function identStop() {
  if (state.mode === "identificacao") state.mode = null;
  state.lastIdentColor = null;
  const btn = $("identBtn");
  btn.textContent = "Iniciar identificação";
  btn.className = "btn btn-primary btn-block";
  $("identStatus").textContent = "Identificação parada";
}

function identifyByPhotoFlow() {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/*";
  input.onchange = async () => {
    const file = input.files[0];
    if (!file) return;
    const dataUrl = await fileToDataUrl(file);
    await showPhotoPreview(dataUrl);
    const res = await pywebview.api.identify(dataUrl, "foto");
    updateQualityPanel(res.quality); // o loop da câmera fica pausado com a foto na tela
    applyIdentificationResult(res);
    drawOverlay(res.bbox, state.lastIdentColor || COLOR_BAD, $("photoPreview"));
  };
  input.click();
}

// Exibe a foto escolhida no lugar do vídeo (mesma área da câmera), pra que o
// resultado da identificação por foto apareça com o mesmo quadro
// verde/vermelho usado na identificação pela webcam.
function showPhotoPreview(dataUrl) {
  if (state.mode === "identificacao") identStop();
  state.photoMode = true;
  const img = $("photoPreview");
  $("video").classList.add("hidden");
  $("videoPlaceholder").classList.add("hidden");
  $("photoPreviewClose").classList.remove("hidden");
  return new Promise((resolve) => {
    img.onload = () => { fitMediaSize(img); resolve(); };
    img.src = dataUrl;
    img.classList.remove("hidden");
  });
}

function exitPhotoPreview() {
  if (!state.photoMode) return;
  state.photoMode = false;
  const img = $("photoPreview");
  img.classList.add("hidden");
  img.src = "";
  $("photoPreviewClose").classList.add("hidden");
  $("video").classList.remove("hidden");
  if (!state.running) $("videoPlaceholder").classList.remove("hidden");
  const overlay = $("overlay");
  overlay.getContext("2d").clearRect(0, 0, overlay.width, overlay.height);
  $("faceChip").classList.add("hidden");
  resetQualityPanel(); // não manter a qualidade da foto ao voltar para a câmera
  if (state.running) fitVideoSize();
}

function applyIdentificationResult(res) {
  if (!res || res.erro) return;
  $("identResult").classList.remove("hidden");
  const nameEl = $("identResultName");
  const metaEl = $("identResultMeta");
  const accessEl = $("identResultAccess");
  if (res.resultado === "identificado") {
    nameEl.textContent = res.nome;
    metaEl.textContent = `Similaridade: ${(res.similaridade * 100).toFixed(1)}% · ${res.tempo_ms} ms`;
    accessEl.textContent = "Acesso autorizado";
    accessEl.className = "ident-result-access ok";
    setHint(`${res.nome} identificado(a).`, "success");
    state.lastIdentColor = COLOR_GOOD;
  } else if (res.resultado === "sem_rosto") {
    nameEl.textContent = "Nenhum rosto detectado";
    metaEl.textContent = `${res.tempo_ms} ms`;
    accessEl.textContent = "";
    accessEl.className = "ident-result-access";
    setHint("Nenhum rosto detectado.", "warn");
    state.lastIdentColor = null;
  } else {
    nameEl.textContent = "Não identificado";
    metaEl.textContent = `Melhor similaridade: ${res.similaridade != null ? (res.similaridade * 100).toFixed(1) + "%" : "—"} · ${res.tempo_ms} ms`;
    accessEl.textContent = "Acesso não autorizado";
    accessEl.className = "ident-result-access no";
    setHint("Rosto não identificado.", "error");
    state.lastIdentColor = COLOR_BAD;
  }
  if (state.mode === "identificacao") {
    drawOverlay(res.bbox, state.lastIdentColor || COLOR_NEUTRAL);
  }
  refreshLogs();
}

// ============================================================
// Pessoas cadastradas
// ============================================================
function wirePeopleControls() {
  $("peopleSearch").addEventListener("input", (e) => {
    state.peopleSearch = e.target.value;
    renderPeopleList();
  });
  $("peopleFilter").addEventListener("change", (e) => {
    state.peopleFilter = e.target.value;
    renderPeopleList();
  });
}

async function refreshPeople() {
  state.people = await pywebview.api.get_people();
  renderPeopleList();
}

function renderPeopleList() {
  const list = $("peopleList");
  const term = state.peopleSearch.toLowerCase();
  const filter = state.peopleFilter;
  const filtered = state.people.filter((p) => {
    if (term && !p.nome.toLowerCase().includes(term)) return false;
    if (filter !== "Todos" && p.categoria !== filter) return false;
    return true;
  });
  list.innerHTML = "";
  if (!filtered.length) {
    list.innerHTML = '<div class="log-empty">Nenhuma pessoa encontrada.</div>';
    return;
  }
  filtered.forEach((p) => {
    const row = document.createElement("div");
    row.className = "person-row";
    row.innerHTML = `
      <div>
        <div class="person-name">${escapeHtml(p.nome)}</div>
        <div class="person-meta">${escapeHtml(p.categoria || "Sem categoria")}${p.matricula ? " · " + escapeHtml(p.matricula) : ""} · ${p.capturas} captura(s)</div>
      </div>
      <button class="person-menu-btn">⋮</button>
    `;
    row.querySelector(".person-menu-btn").addEventListener("click", (e) => openPersonMenu(e, p));
    list.appendChild(row);
  });
}

function openPersonMenu(event, person) {
  event.stopPropagation();
  closePersonMenu();
  const menu = document.createElement("div");
  menu.className = "person-menu";
  menu.id = "activePersonMenu";
  menu.style.left = event.clientX + "px";
  menu.style.top = event.clientY + "px";
  menu.innerHTML = `
    <button data-action="capture">Adicionar captura</button>
    <button data-action="remove">Remover</button>
  `;
  menu.querySelector('[data-action="capture"]').addEventListener("click", () => {
    closePersonMenu();
    startAddCapture(person.nome);
  });
  menu.querySelector('[data-action="remove"]').addEventListener("click", () => {
    closePersonMenu();
    removePerson(person.nome);
  });
  document.body.appendChild(menu);
  setTimeout(() => document.addEventListener("click", closePersonMenu, { once: true }), 0);
}

function closePersonMenu() {
  const el = document.getElementById("activePersonMenu");
  if (el) el.remove();
}

async function removePerson(name) {
  if (!confirm(`Remover o cadastro de ${name}?`)) return;
  const res = await pywebview.api.remove_person(name);
  if (res.ok) {
    toast(`${name} removido(a).`);
    await refreshPeople();
    await refreshState();
  }
}

function startAddCapture(name) {
  if (state.mode) { toast("Finalize a ação atual antes de adicionar uma captura."); return; }
  state.addCaptureTarget = name;
  state.mode = "add_capture";
  goToPage("cadastros");
  setHint(`Posicione o rosto de ${name} para adicionar uma nova captura...`, "info");
}

async function handleAddCaptureTick(res, dataUrl) {
  if (res.erro) return;
  updateQualityPanel(res.quality);
  drawOverlay(res.bbox, res.aprovado ? COLOR_GOOD : COLOR_WARN);
  if (!res.aprovado) return;
  state.mode = null;
  const name = state.addCaptureTarget;
  const addRes = await pywebview.api.add_capture(name, dataUrl);
  if (addRes.ok) {
    toast(`Nova captura adicionada para ${name}.`);
    await refreshPeople();
  } else {
    toast(`Não foi possível adicionar a captura de ${name}: ${addRes.erro || "erro desconhecido"}`);
  }
  setHint("Aguardando ação.");
}

// ============================================================
// Log de reconhecimento
// ============================================================
async function refreshLogs() {
  state.logs = await pywebview.api.get_logs(50);
  renderLogList();
}

function renderLogList() {
  const list = $("logList");
  const rows = state.logExpanded ? state.logs : state.logs.slice(0, 6);
  list.innerHTML = "";
  if (!rows.length) {
    list.innerHTML = '<div class="log-empty">Nenhuma identificação registrada ainda.</div>';
  } else {
    rows.forEach((r) => {
      const ok = r.resultado === "identificado";
      const name = r.nome || (r.resultado === "sem_rosto" ? "Sem rosto" : "Desconhecido");
      const sim = r.similaridade !== "" && r.similaridade != null ? Number(r.similaridade).toFixed(2) : "—";
      const row = document.createElement("div");
      row.className = "log-row";
      row.innerHTML = `
        <span class="log-time">${escapeHtml(formatTimeOnly(r.timestamp))}</span>
        <span class="log-name">${escapeHtml(name)}</span>
        <span class="log-score ${ok ? "ok" : "no"}">${sim}<span class="dot">●</span></span>
        <span class="log-badge ${ok ? "ok" : "no"}">${ok ? "✓" : "✕"} ${ok ? "Sucesso" : "Falha"}</span>
      `;
      list.appendChild(row);
    });
  }
  $("logExpandLink").textContent = state.logExpanded ? "Ver menos" : "Ver todos";
}

function friendlyResult(r) {
  return { identificado: "Identificado", nao_identificado: "Não identificado", sem_rosto: "Sem rosto" }[r] || r;
}

function formatTimestamp(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function formatTimeOnly(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

// ============================================================
// Estado geral / status bar
// ============================================================
async function refreshState() {
  const s = await pywebview.api.get_state();
  $("headerVersion").textContent = s.app_version;
  $("sidebarVersion").textContent = s.app_version;
  $("statusModel").textContent = s.engine_ready
    ? `Modelo: InsightFace ${s.model_name} (CPU)`
    : (s.engine_error ? `Modelo: erro (${s.engine_error})` : "Modelo: carregando...");
  $("retryModelBtn").classList.toggle("hidden", !s.engine_error);
  $("statusDb").textContent = `Banco: ${s.people_count} pessoas`;
  // Se main.py caiu para FRAMELESS=False (fallback do bug de acessibilidade
  // do Windows em janelas frameless), a barra nativa do Windows volta a
  // aparecer — escondemos a barra customizada para não duplicar.
  if (s.frameless === false) {
    $("titlebar")?.classList.add("hidden");
  }
}

// ============================================================
// Toast
// ============================================================
let toastTimer = null;
async function retryModel() {
  const res = await pywebview.api.retry_engine();
  if (res.ok) {
    toast("Carregando o modelo novamente...");
    await refreshState();
  }
}

function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 3000);
}
