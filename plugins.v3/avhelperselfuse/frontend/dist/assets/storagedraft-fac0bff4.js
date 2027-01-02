import { importShared } from './__federation_fn_import-deaf962a.js';
import { u as unwrap, a as apiMessage, e as errorText } from './usepluginapi-015d6772.js';

const {computed,ref} = await importShared('vue');
const DEFAULT_DOWNLOAD_SUBDIR = "成人";
const DEFAULT_LIBRARY_SUBDIR = "AV";
const ILLEGAL_SEGMENT = /[\x00-\x1f<>:"|?*]/;
function str(value, fallback = "") {
  return typeof value === "string" ? value : value === null || value === void 0 ? fallback : String(value);
}
function boolOf(value, fallback) {
  if (typeof value === "boolean") return value;
  if (value === "true" || value === 1 || value === "1") return true;
  if (value === "false" || value === 0 || value === "0") return false;
  return fallback;
}
function normalizeSubdirText(value) {
  return str(value).trim().replace(/\\/g, "/");
}
function subdirIssue(value, field) {
  const text = normalizeSubdirText(value);
  if (!text) return "";
  if (text.startsWith("/") || /^[A-Za-z]:/.test(text)) return `${field} 必须是相对子目录`;
  const parts = text.split("/").map((part) => part.trim()).filter((part) => part && part !== ".");
  if (parts.length > 8) return `${field} 层级过深`;
  if (parts.some((part) => part === ".." || ILLEGAL_SEGMENT.test(part))) return `${field} 含非法路径片段`;
  return "";
}
function joinSubdir(root, subdir) {
  const base = str(root).trim().replace(/\\/g, "/").replace(/\/+$/, "");
  if (!base) return "";
  const sub = normalizeSubdirText(subdir);
  return sub ? `${base}/${sub}` : base;
}
function normParts(value) {
  const text = str(value).trim().replace(/\\/g, "/").replace(/\/+/g, "/").replace(/\/$/, "");
  return text.toLowerCase().split("/").filter(Boolean);
}
function pathsOverlap(left, right) {
  const a = normParts(left);
  const b = normParts(right);
  if (!a.length || !b.length) return false;
  const shorter = Math.min(a.length, b.length);
  for (let i = 0; i < shorter; i += 1) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}
function storageStateFromPayload(payload) {
  const data = payload || {};
  const rule = data.rule || {};
  const org = data.organizer && data.organizer.stored || {};
  const hasDirKey = Object.prototype.hasOwnProperty.call(rule, "mpDirectory");
  const rawDir = str(rule.mpDirectory, "auto").trim();
  const off = rawDir.toLowerCase() === "off" || rawDir === "关闭" || hasDirKey && rawDir === "";
  return {
    mpDirectory: off ? "off" : rawDir || "auto",
    avDownloadSubdir: typeof rule.avDownloadSubdir === "string" ? rule.avDownloadSubdir : DEFAULT_DOWNLOAD_SUBDIR,
    avLibrarySubdir: typeof rule.avLibrarySubdir === "string" ? rule.avLibrarySubdir : DEFAULT_LIBRARY_SUBDIR,
    advancedPaths: boolOf(rule.advancedPaths, false),
    savePath: str(rule.savePath).trim(),
    organizerEnabled: boolOf(org.enabled, true),
    autoFromDownloads: boolOf(org.auto_from_downloads, false)
  };
}
function storagePayloadOf(state) {
  return {
    mpDirectory: state.mpDirectory,
    avDownloadSubdir: normalizeSubdirText(state.avDownloadSubdir),
    avLibrarySubdir: normalizeSubdirText(state.avLibrarySubdir),
    advancedPaths: state.advancedPaths === true,
    savePath: str(state.savePath).trim(),
    organizer: {
      enabled: state.organizerEnabled === true,
      auto_from_downloads: state.autoFromDownloads === true
    }
  };
}
function previewStorage(state, directories2, recommended2) {
  const choice = str(state.mpDirectory).trim();
  const downloadSubdir = normalizeSubdirText(state.avDownloadSubdir);
  const librarySubdir = normalizeSubdirText(state.avLibrarySubdir);
  const legacy = str(state.savePath).trim();
  const advanced = state.advancedPaths === true;
  if (!choice || choice.toLowerCase() === "off") {
    return {
      mode: "off",
      directory: null,
      effectiveDownload: legacy,
      downloadDir: "",
      libraryDir: "",
      error: "",
      note: "已关闭 MP 目录绑定，继续使用旧手写路径。"
    };
  }
  const isAuto = choice.toLowerCase() === "auto";
  let directory = null;
  if (isAuto) {
    const picked = recommended2 && recommended2.selected ? recommended2.selected : null;
    if (picked) {
      directory = {
        value: str(picked.value),
        title: str(picked.title, str(picked.label)),
        label: str(picked.label),
        downloadPath: str(picked.downloadPath),
        libraryPath: str(picked.libraryPath),
        transferType: str(picked.transferType)
      };
    }
  } else {
    directory = directories2.find((item) => item.value === choice) || null;
  }
  if (!directory) {
    return {
      mode: isAuto ? "auto" : "explicit",
      directory: null,
      effectiveDownload: isAuto ? legacy : advanced && legacy ? legacy : "",
      downloadDir: "",
      libraryDir: "",
      error: isAuto ? "" : "所选 MoviePilot 目录不存在或已被修改，请刷新后重新选择",
      note: isAuto ? "未按旧路径匹配到 MoviePilot 目录；现有旧路径保持不变。" : ""
    };
  }
  if (!directory.downloadPath) {
    return {
      mode: isAuto ? "auto" : "explicit",
      directory,
      effectiveDownload: isAuto ? legacy : advanced && legacy ? legacy : "",
      downloadDir: "",
      libraryDir: "",
      error: "所选 MoviePilot 目录未配置下载路径",
      note: ""
    };
  }
  if (!directory.libraryPath) {
    return {
      mode: isAuto ? "auto" : "explicit",
      directory,
      effectiveDownload: isAuto ? legacy : advanced && legacy ? legacy : "",
      downloadDir: "",
      libraryDir: "",
      error: "所选 MoviePilot 目录未配置媒体库路径",
      note: ""
    };
  }
  const downloadDir = joinSubdir(directory.downloadPath, downloadSubdir);
  const libraryDir = joinSubdir(directory.libraryPath, librarySubdir);
  if (pathsOverlap(downloadDir, libraryDir)) {
    return {
      mode: isAuto ? "auto" : "explicit",
      directory,
      effectiveDownload: isAuto ? legacy : advanced && legacy ? legacy : "",
      downloadDir,
      libraryDir,
      error: "推导出的下载目录与整理目录重叠，请调整子目录或更换 MP 目录",
      note: ""
    };
  }
  const effectiveDownload = isAuto ? legacy || downloadDir : advanced && legacy ? legacy : downloadDir;
  return {
    mode: isAuto ? "auto" : "explicit",
    directory,
    effectiveDownload,
    downloadDir,
    libraryDir,
    error: "",
    note: isAuto ? "自动匹配仅作推荐；已有旧路径保持不变，未配置时才使用推导目录。" : ""
  };
}
function storageIssues(state) {
  const issues = [];
  const downloadIssue = subdirIssue(state.avDownloadSubdir, "AV 下载子目录");
  if (downloadIssue) issues.push(downloadIssue);
  const libraryIssue = subdirIssue(state.avLibrarySubdir, "AV 整理子目录");
  if (libraryIssue) issues.push(libraryIssue);
  return issues;
}
const directories = ref([]);
const binding = ref(null);
const recommended = ref(null);
const organizerStored = ref({});
const mediaSource = ref(null);
const draft = ref(storageStateFromPayload(null));
const savedJson = ref(JSON.stringify(storagePayloadOf(draft.value)));
const loaded = ref(false);
const loading = ref(false);
const saving = ref(false);
const loadError = ref("");
const saveError = ref("");
const receipt = ref("");
function normalizeDirectories(raw) {
  if (!Array.isArray(raw)) return [];
  const out = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const row = item;
    const value = str(row.value).trim();
    if (!value) continue;
    out.push({
      value,
      title: str(row.title, str(row.label, value)),
      index: typeof row.index === "number" ? row.index : void 0,
      name: str(row.name),
      label: str(row.label),
      downloadPath: str(row.downloadPath),
      libraryPath: str(row.libraryPath),
      transferType: str(row.transferType)
    });
  }
  return out;
}
function normalizeBinding(raw) {
  if (!raw || typeof raw !== "object") return null;
  const row = raw;
  const selectedRaw = row.selected && typeof row.selected === "object" ? row.selected : null;
  return {
    config: row.config && typeof row.config === "object" ? row.config : {},
    selected: selectedRaw ? {
      value: str(selectedRaw.value || selectedRaw.token),
      title: str(selectedRaw.title, str(selectedRaw.label)),
      label: str(selectedRaw.label),
      name: str(selectedRaw.name),
      downloadPath: str(selectedRaw.downloadPath),
      libraryPath: str(selectedRaw.libraryPath),
      transferType: str(selectedRaw.transferType)
    } : null,
    matchedBy: str(row.matchedBy),
    mode: str(row.mode),
    active: row.active === true,
    downloadRoot: str(row.downloadRoot),
    libraryRoot: str(row.libraryRoot),
    downloadDir: str(row.downloadDir),
    libraryDir: str(row.libraryDir),
    transferType: str(row.transferType),
    error: str(row.error),
    errorMessage: str(row.errorMessage),
    warnings: Array.isArray(row.warnings) ? row.warnings.map((item) => str(item)).filter(Boolean) : []
  };
}
function normalizeMediaSource(raw) {
  if (!raw || typeof raw !== "object") return null;
  const row = raw;
  return {
    id: str(row.id, "javdb"),
    name: str(row.name, "JAVDB"),
    registered: row.registered !== false,
    recognizeSource: str(row.recognizeSource),
    searchSource: str(row.searchSource),
    scrapSource: str(row.scrapSource),
    pluginFirst: row.pluginFirst === true
  };
}
function applyStoragePayload(payload) {
  const data = payload || {};
  directories.value = normalizeDirectories(data.directories);
  binding.value = normalizeBinding(data.binding);
  recommended.value = normalizeBinding(data.recommended);
  organizerStored.value = data.organizer && data.organizer.stored || {};
  mediaSource.value = normalizeMediaSource(data.mediaSource);
  draft.value = storageStateFromPayload(data);
  savedJson.value = JSON.stringify(storagePayloadOf(draft.value));
  loaded.value = true;
  loadError.value = "";
}
function resetStorageDraft() {
  let parsed;
  try {
    const raw = JSON.parse(savedJson.value);
    const org = raw.organizer || {};
    parsed = {
      mpDirectory: str(raw.mpDirectory, "auto"),
      avDownloadSubdir: typeof raw.avDownloadSubdir === "string" ? raw.avDownloadSubdir : DEFAULT_DOWNLOAD_SUBDIR,
      avLibrarySubdir: typeof raw.avLibrarySubdir === "string" ? raw.avLibrarySubdir : DEFAULT_LIBRARY_SUBDIR,
      advancedPaths: raw.advancedPaths === true,
      savePath: str(raw.savePath),
      organizerEnabled: boolOf(org.enabled, true),
      autoFromDownloads: boolOf(org.auto_from_downloads, false)
    };
  } catch {
    parsed = storageStateFromPayload(null);
  }
  draft.value = parsed;
  saveError.value = "";
  receipt.value = "";
}
function responseFailed(raw) {
  return !!raw && typeof raw === "object" && raw.success === false;
}
async function loadStorage(api, force = false) {
  if (!api || typeof api.get !== "function") return;
  if (loaded.value && !force) return;
  loading.value = true;
  loadError.value = "";
  try {
    const raw = await api.get("plugin/storage");
    const payload = unwrap(raw) || {};
    if (responseFailed(raw) || payload.success === false) {
      loadError.value = apiMessage(raw) || apiMessage(payload) || "读取存储设置失败";
      return;
    }
    applyStoragePayload(payload);
  } catch (err) {
    loadError.value = errorText(err);
  } finally {
    loading.value = false;
  }
}
async function saveStorage(api) {
  if (!api || typeof api.post !== "function") {
    return { ok: false, message: "宿主 api 不可用" };
  }
  if (saving.value) return { ok: false, message: "正在保存" };
  const state = draft.value;
  const issues = storageIssues(state);
  if (issues.length) {
    saveError.value = issues.join("；");
    return { ok: false, message: saveError.value };
  }
  const preview = previewStorage(state, directories.value, recommended.value);
  if (preview.error && preview.mode === "explicit" && !state.advancedPaths) {
    saveError.value = preview.error;
    return { ok: false, message: preview.error };
  }
  saving.value = true;
  saveError.value = "";
  receipt.value = "保存中";
  try {
    const raw = await api.post("plugin/storage", storagePayloadOf(state));
    const payload = unwrap(raw) || {};
    if (responseFailed(raw) || payload.success === false) {
      saveError.value = apiMessage(raw) || apiMessage(payload) || "保存失败";
      receipt.value = "保存失败";
      return { ok: false, message: saveError.value };
    }
    applyStoragePayload(payload);
    receipt.value = "已保存";
    return { ok: true, message: str(payload.message, "存储与目录设置已保存") };
  } catch (err) {
    saveError.value = errorText(err);
    receipt.value = "保存失败";
    return { ok: false, message: saveError.value };
  } finally {
    saving.value = false;
  }
}
const storageDirty = computed(
  () => JSON.stringify(storagePayloadOf(draft.value)) !== savedJson.value
);
const storageDirectories = directories;
const storageBinding = binding;
const storageRecommended = recommended;
const storageMediaSource = mediaSource;
const storageDraft = draft;
const storageLoaded = loaded;
const storageLoading = loading;
const storageSaving = saving;
const storageLoadError = loadError;
const storageSaveError = saveError;
const storageReceipt = receipt;

export { storageDraft as a, storageRecommended as b, storageDirectories as c, storageLoadError as d, storageLoading as e, storageLoaded as f, storageBinding as g, storageSaving as h, storageReceipt as i, storageSaveError as j, storageMediaSource as k, loadStorage as l, storageDirty as m, saveStorage as n, previewStorage as p, resetStorageDraft as r, subdirIssue as s };
