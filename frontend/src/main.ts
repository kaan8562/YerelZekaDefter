import "./style.css";
import { api, ApiError, type FileContent, type FileEntry, type HealthInfo } from "./api";
import { renderEmpty, renderNote } from "./viewer";

// ---------------------------------------------------------------------------
// pywebview köprüsü (yalnızca masaüstü modunda bulunur)
// ---------------------------------------------------------------------------

declare global {
  interface Window {
    pywebview?: { api: { select_folder(): Promise<string | null> } };
  }
}

// ---------------------------------------------------------------------------
// DOM
// ---------------------------------------------------------------------------

function $<T extends HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`#${id} bulunamadı`);
  return el as T;
}

const els = {
  folderForm: $<HTMLFormElement>("folder-form"),
  folderInput: $<HTMLInputElement>("folder-input"),
  pickFolder: $<HTMLButtonElement>("pick-folder"),
  health: $<HTMLDivElement>("health"),
  healthText: $<HTMLSpanElement>("health-text"),
  banner: $<HTMLDivElement>("ollama-banner"),
  upDir: $<HTMLButtonElement>("up-dir"),
  refresh: $<HTMLButtonElement>("refresh"),
  dirLabel: $<HTMLSpanElement>("dir-label"),
  filter: $<HTMLInputElement>("filter"),
  fileList: $<HTMLUListElement>("file-list"),
  modelInput: $<HTMLInputElement>("model-input"),
  modelList: $<HTMLDataListElement>("model-list"),
  thresholdInput: $<HTMLInputElement>("threshold-input"),
  removeOriginal: $<HTMLInputElement>("remove-original"),
  fileName: $<HTMLSpanElement>("file-name"),
  fileInfo: $<HTMLSpanElement>("file-info"),
  convertBtn: $<HTMLButtonElement>("convert-btn"),
  summarizeBtn: $<HTMLButtonElement>("summarize-btn"),
  viewer: $<HTMLElement>("viewer"),
  loading: $<HTMLDivElement>("loading"),
  loadingText: $<HTMLDivElement>("loading-text"),
  loadingElapsed: $<HTMLDivElement>("loading-elapsed"),
  toasts: $<HTMLDivElement>("toasts"),
};

// ---------------------------------------------------------------------------
// Durum
// ---------------------------------------------------------------------------

const STORAGE = {
  dir: "notes.lastDir",
  model: "notes.model",
  threshold: "notes.threshold",
};

// localStorage bazı ortamlarda (ör. pywebview özel modu) bulunmayabilir.
const store = {
  get(key: string): string | null {
    try {
      return window.localStorage?.getItem(key) ?? null;
    } catch {
      return null;
    }
  },
  set(key: string, value: string): void {
    try {
      window.localStorage?.setItem(key, value);
    } catch {
      /* depolama yoksa ayarlar yalnızca bu oturumda geçerli */
    }
  },
};

const state = {
  dir: null as string | null,
  parent: null as string | null,
  files: [] as FileEntry[],
  selected: null as FileContent | null,
  busy: false,
  health: null as HealthInfo | null,
};

// ---------------------------------------------------------------------------
// Yardımcılar
// ---------------------------------------------------------------------------

type ToastKind = "info" | "success" | "error" | "warn";

function toast(message: string, kind: ToastKind = "info", ms = 5000): void {
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  el.textContent = message;
  el.addEventListener("click", () => el.remove());
  els.toasts.appendChild(el);
  window.setTimeout(() => el.remove(), ms);
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return String(err);
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function currentModel(): string | undefined {
  const value = els.modelInput.value.trim();
  return value || undefined;
}

function currentThreshold(): number {
  const n = Number.parseInt(els.thresholdInput.value, 10);
  return Number.isFinite(n) && n > 0 ? n : state.health?.default_threshold ?? 300;
}

let elapsedTimer: number | undefined;

function setBusy(busy: boolean, message = "Yapay zeka çalışıyor…"): void {
  state.busy = busy;
  document.body.classList.toggle("busy", busy);
  els.loading.hidden = !busy;
  els.loadingText.textContent = message;
  window.clearInterval(elapsedTimer);
  if (busy) {
    const started = Date.now();
    els.loadingElapsed.textContent = "0 sn";
    elapsedTimer = window.setInterval(() => {
      const s = Math.floor((Date.now() - started) / 1000);
      els.loadingElapsed.textContent = s < 60 ? `${s} sn` : `${Math.floor(s / 60)} dk ${s % 60} sn`;
    }, 1000);
  }
  updateActionButtons();
}

function updateActionButtons(): void {
  const file = state.selected;
  const aiReady = !!state.health?.ollama;
  els.convertBtn.disabled = state.busy || !aiReady || !file || file.ext !== ".txt";
  els.summarizeBtn.disabled = state.busy || !aiReady || !file;
  els.refresh.disabled = state.busy || !state.dir;
  els.upDir.disabled = state.busy || !state.parent;
}

// ---------------------------------------------------------------------------
// Sağlık kontrolü
// ---------------------------------------------------------------------------

async function checkHealth(): Promise<void> {
  try {
    const info = await api.health(currentModel());
    state.health = info;

    if (!els.modelInput.value) els.modelInput.value = info.default_model;
    if (!els.thresholdInput.value) els.thresholdInput.value = String(info.default_threshold);
    els.modelList.replaceChildren(
      ...info.models.map((m) => Object.assign(document.createElement("option"), { value: m })),
    );
    if (!els.folderInput.value) els.folderInput.placeholder = `Klasör yolu, ör. ${info.notes_root}`;

    els.health.classList.remove("health-ok", "health-warn", "health-down", "health-unknown");
    if (!info.ollama) {
      els.health.classList.add("health-down");
      els.healthText.textContent = "Ollama kapalı";
      showBanner(
        "⚠ Ollama servisine ulaşılamıyor. Yapay zeka özellikleri devre dışı. " +
          "Başlatmak için terminalde: systemctl start ollama  (veya: ollama serve)",
      );
    } else if (!info.model_available) {
      els.health.classList.add("health-warn");
      els.healthText.textContent = `Model yok: ${info.model}`;
      showBanner(`⚠ ${info.message}`);
    } else {
      els.health.classList.add("health-ok");
      els.healthText.textContent = `Ollama hazır · ${info.model}`;
      showBanner(null);
    }
    els.health.title = info.message;
  } catch (err) {
    state.health = null;
    els.health.className = "health health-down";
    els.healthText.textContent = "Backend yok";
    showBanner(`⚠ ${errorMessage(err)}`);
  }
  updateActionButtons();
}

function showBanner(message: string | null): void {
  els.banner.hidden = !message;
  els.banner.textContent = message ?? "";
}

// ---------------------------------------------------------------------------
// Klasör ve dosya listesi
// ---------------------------------------------------------------------------

async function openFolder(dir: string, { quiet = false } = {}): Promise<void> {
  try {
    const result = await api.listFiles(dir);
    state.dir = result.dir;
    state.parent = result.parent;
    state.files = result.files;
    els.folderInput.value = result.dir;
    els.dirLabel.textContent = result.dir;
    els.dirLabel.title = result.dir;
    store.set(STORAGE.dir, result.dir);

    if (state.selected && !result.files.some((f) => f.path === state.selected?.path)) {
      clearSelection();
    }
    renderFileList();
  } catch (err) {
    if (!quiet) toast(errorMessage(err), "error");
  }
  updateActionButtons();
}

function renderFileList(): void {
  const query = els.filter.value.trim().toLocaleLowerCase("tr");
  const files = state.files.filter((f) => f.name.toLocaleLowerCase("tr").includes(query));

  if (!files.length) {
    const li = document.createElement("li");
    li.className = "file-empty";
    li.textContent = state.files.length ? "Eşleşen dosya yok." : "Bu klasörde .txt veya .md dosyası yok.";
    els.fileList.replaceChildren(li);
    return;
  }

  els.fileList.replaceChildren(
    ...files.map((f) => {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "file-item";
      btn.dataset.path = f.path;
      if (state.selected?.path === f.path) btn.classList.add("active");

      const badge = document.createElement("span");
      badge.className = `badge badge-${f.ext.slice(1)}`;
      badge.textContent = f.ext.slice(1).toUpperCase();

      const name = document.createElement("span");
      name.className = "file-item-name";
      name.textContent = f.name;

      const meta = document.createElement("span");
      meta.className = "file-item-meta";
      meta.textContent = `${formatSize(f.size)} · ${new Date(f.modified).toLocaleString("tr-TR")}`;

      btn.append(badge, name, meta);
      btn.addEventListener("click", () => void selectFile(f.path));
      li.appendChild(btn);
      return li;
    }),
  );
}

function clearSelection(): void {
  state.selected = null;
  els.fileName.textContent = "Bir dosya seçin";
  els.fileInfo.textContent = "";
  renderEmpty(els.viewer, "Soldan bir not seçin.");
}

async function selectFile(path: string): Promise<void> {
  if (state.busy) return;
  try {
    const file = await api.getFile(path);
    state.selected = file;
    els.fileName.textContent = file.name;
    els.fileInfo.textContent =
      `${file.words.toLocaleString("tr-TR")} kelime` + (file.has_summary ? " · özet var" : "");
    renderNote(els.viewer, file.content, file.ext);
    els.fileList.querySelectorAll<HTMLButtonElement>(".file-item").forEach((b) => {
      b.classList.toggle("active", b.dataset.path === file.path);
    });
  } catch (err) {
    toast(errorMessage(err), "error");
  }
  updateActionButtons();
}

// ---------------------------------------------------------------------------
// Yapay zeka işlemleri
// ---------------------------------------------------------------------------

async function convertSelected(overwrite = false): Promise<void> {
  const file = state.selected;
  if (!file || file.ext !== ".txt" || state.busy) return;

  setBusy(true, `“${file.name}” Markdown'a dönüştürülüyor…`);
  try {
    const result = await api.convert({
      path: file.path,
      model: currentModel(),
      overwrite,
      remove_original: els.removeOriginal.checked,
    });
    toast(`Dönüştürüldü: ${result.path}\nYedek: ${result.backup}`, "success", 7000);
    setBusy(false);
    if (state.dir) await openFolder(state.dir);
    await selectFile(result.path);
  } catch (err) {
    setBusy(false);
    if (err instanceof ApiError && err.status === 409 && err.code === "MD_EXISTS") {
      if (window.confirm(err.message)) await convertSelected(true);
      return;
    }
    toast(errorMessage(err), "error", 8000);
    if (err instanceof ApiError && err.status === 503) void checkHealth();
  }
}

async function summarizeSelected(overwrite = false): Promise<void> {
  const file = state.selected;
  if (!file || state.busy) return;

  const threshold = currentThreshold();
  if (file.words <= threshold && !file.has_summary) {
    toast(`Not ${file.words} kelime; özet için eşik ${threshold} kelime.`, "warn");
    return;
  }

  setBusy(true, `“${file.name}” özetleniyor…`);
  try {
    const result = await api.summarize({ path: file.path, model: currentModel(), threshold, overwrite });
    setBusy(false);
    if (result.status === "skipped") {
      toast(result.message, "warn");
      return;
    }
    const how = result.chunks > 1 ? ` (${result.chunks} parça, map-reduce)` : "";
    toast(`Özet eklendi${how}. Yedek: ${result.backup}`, "success", 7000);
    if (state.dir) await openFolder(state.dir, { quiet: true });
    await selectFile(result.path);
  } catch (err) {
    setBusy(false);
    if (err instanceof ApiError && err.status === 409 && err.code === "SUMMARY_EXISTS") {
      if (window.confirm(err.message)) await summarizeSelected(true);
      return;
    }
    toast(errorMessage(err), "error", 8000);
    if (err instanceof ApiError && err.status === 503) void checkHealth();
  }
}

// ---------------------------------------------------------------------------
// Olaylar
// ---------------------------------------------------------------------------

els.folderForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const dir = els.folderInput.value.trim();
  if (dir) void openFolder(dir);
});

els.pickFolder.addEventListener("click", async () => {
  const picked = await window.pywebview?.api.select_folder();
  if (picked) void openFolder(picked);
});

els.upDir.addEventListener("click", () => {
  if (state.parent) void openFolder(state.parent);
});

els.refresh.addEventListener("click", () => {
  if (state.dir) void openFolder(state.dir);
});

els.filter.addEventListener("input", renderFileList);
els.convertBtn.addEventListener("click", () => void convertSelected());
els.summarizeBtn.addEventListener("click", () => void summarizeSelected());

els.modelInput.addEventListener("change", () => {
  store.set(STORAGE.model, els.modelInput.value.trim());
  void checkHealth();
});
els.thresholdInput.addEventListener("change", () => {
  store.set(STORAGE.threshold, String(currentThreshold()));
});

function enableNativePicker(): void {
  if (window.pywebview?.api?.select_folder) els.pickFolder.hidden = false;
}
window.addEventListener("pywebviewready", enableNativePicker);

// ---------------------------------------------------------------------------
// Başlangıç
// ---------------------------------------------------------------------------

async function init(): Promise<void> {
  els.modelInput.value = store.get(STORAGE.model) ?? "";
  els.thresholdInput.value = store.get(STORAGE.threshold) ?? "";
  enableNativePicker();
  renderEmpty(els.viewer, "Soldan bir klasör açın ve bir not seçin.");

  await checkHealth();
  window.setInterval(() => {
    if (!state.busy) void checkHealth();
  }, 15000);

  const lastDir = store.get(STORAGE.dir);
  if (lastDir) await openFolder(lastDir, { quiet: true });
}

init().catch((err) => toast(`Başlatma hatası: ${errorMessage(err)}`, "error", 10000));
