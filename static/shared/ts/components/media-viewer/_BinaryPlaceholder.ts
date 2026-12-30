/**
 * BinaryPlaceholder - Handles display of binary files that can't be previewed
 */

import { escapeHtml } from "@/utils/escape-html";
import type { MediaViewerConfig } from './types';

export class BinaryPlaceholder {
  private config: MediaViewerConfig;

  constructor(config: MediaViewerConfig) {
    this.config = config;
  }

  /**
   * Render a placeholder for binary files
   */
  render(container: HTMLElement, filePath: string): void {
    const wrapper = document.createElement("div");
    wrapper.className = "media-viewer-binary-wrapper";

    const fileName = filePath.split("/").pop() || filePath;
    const ext = filePath.substring(filePath.lastIndexOf(".")).toLowerCase();

    wrapper.innerHTML = `
      <div class="media-viewer-binary-content">
        <i class="fas fa-file-archive media-viewer-binary-icon"></i>
        <h3>Binary File</h3>
        <p class="media-viewer-binary-filename">${escapeHtml(fileName)}</p>
        <p class="media-viewer-binary-info">
          This file type (${escapeHtml(ext)}) cannot be displayed in the editor.
        </p>
        <button class="btn-primary media-viewer-download-btn">
          <i class="fas fa-download"></i> Download
        </button>
      </div>
    `;

    container.appendChild(wrapper);

    // Setup download button
    const downloadBtn = wrapper.querySelector(".media-viewer-download-btn");
    downloadBtn?.addEventListener("click", () => {
      this.downloadFile(filePath);
    });
  }

  /**
   * Download the file
   */
  private downloadFile(filePath: string): void {
    const url = this.config.getFileUrl(filePath, true, true);
    const a = document.createElement("a");
    a.href = url;
    a.download = filePath.split("/").pop() || "download";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    this.config.onDownload?.(filePath);
  }
}
