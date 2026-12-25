/**
 * Citation Renderer Module
 * Handles rendering of citation cards in the DOM
 */

import { safeLinkUrl } from "@/utils/safe-url";
import { escapeHtml } from "@/utils/escape-html";
import { Citation } from "./types";

export class CitationRenderer {
  private selectedCards: Set<string> = new Set();

  /**
   * Set selected cards
   */
  public setSelectedCards(selected: Set<string>): void {
    this.selectedCards = selected;
  }

  /**
   * Render citations to container
   */
  public renderCitations(
    citations: Citation[],
    containerId: string = "citations-cards-container",
  ): void {
    const container = document.getElementById(containerId);
    if (!container) {
      console.error(`[CitationRenderer] Container ${containerId} not found`);
      return;
    }

    if (citations.length === 0) {
      container.innerHTML = "";
      return;
    }

    container.innerHTML = citations
      .map((citation) => this.createCardHTML(citation))
      .join("");

    console.log(
      `[CitationRenderer] Rendered ${citations.length} citation cards`,
    );
  }

  /**
   * Create HTML for a single citation card
   */
  private createCardHTML(citation: Citation): string {
    const authors = this.formatAuthors(citation.authors);
    const citationCount = citation.citation_count || 0;
    const citationClass = citationCount > 100 ? "high-citations" : "";
    const isSelected = this.selectedCards.has(citation.key);

    return `
<div class="citation-card ${isSelected ? "selected" : ""}"
     draggable="true"
     data-citation-key="${escapeHtml(citation.key)}"
     data-citation-title="${escapeHtml(citation.title || "")}"
     data-expanded="false">
  <!-- Drag Handle Icon -->
  <div class="citation-drag-handle" title="Drag to insert">
    <i class="fas fa-grip-vertical"></i>
  </div>

  <!-- Upper Right Corner: Metrics & Checkbox -->
  <div class="citation-metrics-corner">
    ${citationCount > 0 ? `<span class="citation-count-badge ${citationClass}">${escapeHtml(citationCount)} cited</span>` : ""}
    ${citation.impact_factor ? `<span class="impact-factor-badge">IF ${escapeHtml(citation.impact_factor)}</span>` : ""}
    <input type="checkbox"
           class="citation-checkbox"
           data-citation-key="${escapeHtml(citation.key)}"
           ${isSelected ? "checked" : ""}
           title="Select for bulk insert">
  </div>

  <!-- Compact View (Always Visible) -->
  <div class="citation-compact-view">
    <!-- Line 1: Key | Authors | Journal • Year -->
    <div class="citation-meta-line">
      <span class="citation-key">${escapeHtml(citation.key)}</span>
      <span class="citation-authors-inline">${escapeHtml(authors)}</span>
      ${citation.journal ? `<span class="meta-dot">•</span>` : ""}
      ${citation.journal ? `<span class="citation-journal-inline">${escapeHtml(citation.journal)}</span>` : ""}
      ${citation.year ? `<span class="meta-dot">•</span><span class="citation-year">${escapeHtml(citation.year)}</span>` : ""}
    </div>
    <!-- Line 2: Title -->
    <div class="citation-title-line">${escapeHtml(citation.title || "Untitled")}</div>
  </div>

  <!-- Expanded View (Hidden by default, shown on double-click) -->
  <div class="citation-expanded-view" style="display: none;">
    ${citation.abstract ? `<div class="citation-abstract"><strong>Abstract:</strong> ${escapeHtml(citation.abstract)}</div>` : ""}
    ${citation.doi ? `<div class="citation-doi"><strong>DOI:</strong> <a href="https://doi.org/${escapeHtml(citation.doi)}" target="_blank">${escapeHtml(citation.doi)}</a></div>` : ""}
    ${citation.url ? `<div class="citation-url"><strong>URL:</strong> ${this.link(citation.url)}</div>` : ""}
    ${citation.publisher ? `<div class="citation-publisher"><strong>Publisher:</strong> ${escapeHtml(citation.publisher)}</div>` : ""}
  </div>
</div>`;
  }

  /** The paper's address: a link when it is a web address, else its text. */
  private link(url: string): string {
    const text = escapeHtml(url);
    return safeLinkUrl(url) ? `<a href="${text}" target="_blank">${text}</a>` : text;
  }

  /**
   * Format authors for display
   */
  private formatAuthors(authors: string[] | undefined): string {
    if (!Array.isArray(authors) || authors.length === 0) {
      return "Unknown authors";
    }

    const displayAuthors = authors.slice(0, 3).join(", ");
    return authors.length > 3 ? `${displayAuthors} et al.` : displayAuthors;
  }

}
