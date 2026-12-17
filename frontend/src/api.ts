// Backend REST API istemcisi.

export interface HealthInfo {
  status: string;
  ollama: boolean;
  model: string;
  model_available: boolean;
  models: string[];
  message: string;
  notes_root: string;
  default_model: string;
  default_threshold: number;
}

export interface FileEntry {
  name: string;
  path: string;
  ext: ".txt" | ".md";
  size: number;
  modified: string;
}

export interface FileList {
  dir: string;
  parent: string | null;
  files: FileEntry[];
}

export interface FileContent {
  path: string;
  name: string;
  ext: ".txt" | ".md";
  content: string;
  words: number;
  has_summary: boolean;
}

export interface ConvertResult {
  status: "converted";
  path: string;
  backup: string;
  target_backup: string | null;
  original_removed: boolean;
  words: number;
}

export type SummarizeResult =
  | {
      status: "summarized";
      path: string;
      backup: string;
      words: number;
      chunks: number;
      summary: string[];
      replaced: boolean;
    }
  | {
      status: "skipped";
      path: string;
      words: number;
      threshold: number;
      message: string;
    };

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function extractDetail(body: unknown): { message: string; code?: string } {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return { message: detail };
    if (detail && typeof detail === "object" && "message" in detail) {
      const d = detail as { message: string; code?: string };
      return { message: d.message, code: d.code };
    }
    if (Array.isArray(detail)) {
      // Pydantic doğrulama hataları
      return { message: detail.map((d) => d?.msg ?? String(d)).join("; ") };
    }
  }
  return { message: "Bilinmeyen hata" };
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(url, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, "Backend sunucusuna ulaşılamıyor. Sunucu çalışıyor mu?");
  }

  let body: unknown = null;
  const text = await resp.text();
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = { detail: text };
    }
  }

  if (!resp.ok) {
    const { message, code } = extractDetail(body);
    throw new ApiError(resp.status, message, code);
  }
  return body as T;
}

const qs = (params: Record<string, string>) => new URLSearchParams(params).toString();

export const api = {
  health: (model?: string) =>
    request<HealthInfo>(`/api/health${model ? `?${qs({ model })}` : ""}`),

  listFiles: (dir: string) => request<FileList>(`/api/files?${qs({ dir })}`),

  getFile: (path: string) => request<FileContent>(`/api/file?${qs({ path })}`),

  convert: (opts: { path: string; model?: string; overwrite?: boolean; remove_original?: boolean }) =>
    request<ConvertResult>("/api/convert", { method: "POST", body: JSON.stringify(opts) }),

  summarize: (opts: { path: string; model?: string; threshold?: number; overwrite?: boolean }) =>
    request<SummarizeResult>("/api/summarize", { method: "POST", body: JSON.stringify(opts) }),
};
