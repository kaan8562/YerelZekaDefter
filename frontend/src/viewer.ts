// Not içeriğini görüntüler: .txt ham metin, .md güvenli şekilde biçimlendirilmiş HTML.

import DOMPurify from "dompurify";
import hljs from "highlight.js/lib/common";
import { marked } from "marked";
import "highlight.js/styles/github.css";

marked.setOptions({ gfm: true, breaks: false });

// Bağlantıların harici açılması için güvenli öznitelikler ekle.
DOMPurify.addHook("afterSanitizeAttributes", (node) => {
  if (node instanceof HTMLAnchorElement) {
    node.setAttribute("rel", "noopener noreferrer");
    node.setAttribute("target", "_blank");
  }
});

export function renderMarkdown(source: string): string {
  const html = marked.parse(source, { async: false }) as string;
  return DOMPurify.sanitize(html, {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ["style", "form", "input", "button", "iframe"],
  });
}

export function renderNote(container: HTMLElement, content: string, ext: string): void {
  container.classList.remove("empty", "plain", "markdown");
  container.replaceChildren();

  if (ext === ".md") {
    container.classList.add("markdown");
    container.innerHTML = renderMarkdown(content);
    container.querySelectorAll<HTMLElement>("pre code").forEach((block) => {
      hljs.highlightElement(block);
    });
  } else {
    container.classList.add("plain");
    const pre = document.createElement("pre");
    pre.className = "plain-text";
    pre.textContent = content; // textContent: HTML enjeksiyonu yok
    container.appendChild(pre);
  }
  container.scrollTop = 0;
}

export function renderEmpty(container: HTMLElement, message: string): void {
  container.classList.remove("plain", "markdown");
  container.classList.add("empty");
  const p = document.createElement("p");
  p.textContent = message;
  container.replaceChildren(p);
}
