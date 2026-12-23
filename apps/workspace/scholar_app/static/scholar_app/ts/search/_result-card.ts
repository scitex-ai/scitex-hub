/**
 * Result Card Module
 *
 * Handles creation and interaction of search result cards:
 * - Card HTML generation
 * - Selection state management
 * - Click/keyboard handlers
 */

import { escapeHtml } from "@/utils/escape-html";
import { safeLinkUrl } from "@/utils/safe-url";
import { SearchResult } from "./types";
import { updateToolbarState } from "./_results-toolbar";
import { hideSearchLoading } from "./_search-loading";

// Debounce toolbar updates to avoid O(n²) DOM queries when adding many cards
let toolbarUpdateTimeout: ReturnType<typeof setTimeout> | null = null;
function debouncedToolbarUpdate(): void {
  if (toolbarUpdateTimeout) clearTimeout(toolbarUpdateTimeout);
  toolbarUpdateTimeout = setTimeout(() => {
    updateToolbarState();
    toolbarUpdateTimeout = null;
  }, 100); // Update at most every 100ms
}

/**
 * Create a result card element
 */
export function createResultCard(result: SearchResult): HTMLElement {
  const cardDiv = document.createElement("div");
  cardDiv.className = "result-card";
  cardDiv.setAttribute("data-paper-id", result.id || "");
  cardDiv.setAttribute("data-title", result.title || "");
  cardDiv.setAttribute("data-authors", result.authors || "");
  cardDiv.setAttribute("data-year", (result.year || "").toString());
  cardDiv.setAttribute("data-journal", result.journal || "");
  cardDiv.setAttribute("data-doi", result.doi || "");

  // Build meta info
  const metaParts: string[] = [];
  if (result.authors) {
    metaParts.push(
      `<span class="authors">${escapeHtml(result.authors)}</span>`,
    );
  }
  // Journal + IF as single warning badge
  if (result.journal) {
    const ifValue = result.impact_factor
      ? parseFloat(String(result.impact_factor)).toFixed(1)
      : null;
    const ifText = ifValue ? ` (IF ${ifValue})` : "";
    metaParts.push(
      `<span class="journal-badge">${escapeHtml(result.journal)}${ifText}</span>`,
    );
  }
  if (result.citations && result.citations > 0) {
    const formattedCitations = result.citations.toLocaleString();
    metaParts.push(`<span class="citations">${formattedCitations}</span>`);
  }
  // Source badge
  if (result.source) {
    metaParts.push(
      `<span class="source-badge">${escapeHtml(result.source.toUpperCase())}</span>`,
    );
  }

  // PDF status badge
  const isOpenAccess =
    result.is_open_access ||
    result.source === "arxiv" ||
    result.source === "pmc" ||
    result.source === "biorxiv" ||
    result.source === "doaj" ||
    result.source === "plos";
  const pdfBadgeData = `data-status="unknown" data-doi="${escapeHtml(result.doi || "")}" data-arxiv-id="${escapeHtml(result.arxivId || "")}" data-pmid="${escapeHtml(result.pmid || "")}" data-is-open-access="${isOpenAccess}" data-source="${escapeHtml(result.source || "")}" data-pdf-url="${escapeHtml(result.pdf_url || "")}"`;
  metaParts.push(
    `<span class="pdf-status-badge" ${pdfBadgeData} title="PDF status"><i class="fas fa-file-pdf"></i><span class="pdf-status-text">PDF</span></span>`,
  );

  // Abstract
  const fullAbstract = result.abstract || "";
  const hasAbstract = fullAbstract.length > 0;

  // External URL
  const externalUrl =
    safeLinkUrl(
      result.externalUrl || (result.doi ? `https://doi.org/${result.doi}` : "#"),
    ) ?? "#";

  // Build ranking reasons for "why this rank?" hint
  const rankReasons: string[] = [];
  if (result.title) rankReasons.push("title");
  if (hasAbstract) rankReasons.push("abstract");
  if (result.citations && result.citations >= 100)
    rankReasons.push("high citations");
  else if (result.citations && result.citations >= 10)
    rankReasons.push("citations");
  const currentYear = new Date().getFullYear();
  const resultYear = parseInt(String(result.year)) || 0;
  if (resultYear >= currentYear - 2) rankReasons.push("recent");
  if (result.impact_factor && parseFloat(String(result.impact_factor)) >= 5)
    rankReasons.push("high IF");

  const rankHint =
    rankReasons.length > 0 ? `Matches: ${rankReasons.join(" • ")}` : "";

  cardDiv.innerHTML = `
    <div class="result-checkbox">
      <input type="checkbox" class="paper-select" />
    </div>
    <div class="result-content">
      <div class="result-title">
        <a href="${escapeHtml(externalUrl)}" target="_blank" rel="noopener">${escapeHtml(result.title || "Unknown Title")}</a>
      </div>
      <div class="result-meta">
        ${metaParts.join(" · ")}
      </div>
      <div class="result-snippet ${hasAbstract ? "expandable" : ""}" data-full-abstract="${escapeHtml(fullAbstract)}" data-expanded="false">${hasAbstract ? escapeHtml(fullAbstract) : "..."}</div>
      ${rankHint ? `<div class="result-rank-hint">${rankHint}</div>` : ""}
    </div>
    <div class="result-right">
      <span class="year-badge">${escapeHtml(result.year || "—")}</span>
      <div class="result-actions">
        <button type="button" title="Copy citation" class="cite-btn"><i class="fas fa-quote-left"></i></button>
        <button type="button" title="Save to library" class="save-btn"><i class="fas fa-bookmark"></i></button>
        <button type="button" title="Open external" class="external-btn"><i class="fas fa-external-link-alt"></i></button>
      </div>
    </div>
  `;

  cardDiv
    .querySelector(".external-btn")
    ?.addEventListener("click", () => window.open(externalUrl, "_blank"));

  // Setup abstract expansion handler
  const snippetEl = cardDiv.querySelector(
    ".result-snippet.expandable",
  ) as HTMLElement | null;
  if (snippetEl) {
    snippetEl.addEventListener("click", (e: MouseEvent) => {
      e.stopPropagation(); // Prevent card selection
      const isExpanded = snippetEl.dataset.expanded === "true";
      snippetEl.dataset.expanded = isExpanded ? "false" : "true";
      snippetEl.classList.toggle("expanded", !isExpanded);
    });
  }

  // Setup save and cite button handlers
  const saveBtn = cardDiv.querySelector(".save-btn") as HTMLElement | null;
  const citeBtn = cardDiv.querySelector(".cite-btn") as HTMLElement | null;

  if (saveBtn) {
    saveBtn.addEventListener("click", (e: MouseEvent) => {
      e.stopPropagation();
      if (window.saveToProject) {
        window.saveToProject(saveBtn, result.id);
      }
    });
  }

  if (citeBtn) {
    citeBtn.addEventListener("click", (e: MouseEvent) => {
      e.stopPropagation();
      if (window.copyCitation) {
        window.copyCitation(citeBtn, result.id);
      }
    });
  }

  return cardDiv;
}

/**
 * Update card visual state based on selection
 */
export function updateCardSelectedState(
  card: HTMLElement,
  selected: boolean,
): void {
  if (selected) {
    card.classList.add("selected");
  } else {
    card.classList.remove("selected");
  }
  updateToolbarState();
}

/**
 * Setup selection handlers for a result card
 */
export function setupCardSelectionHandlers(card: HTMLElement): void {
  const checkbox = card.querySelector(
    ".paper-select, .paper-select-checkbox",
  ) as HTMLInputElement | null;

  // Click on card body toggles selection (not on checkbox or links).
  // NOTE: the checkbox itself must NOT be re-toggled here: the browser
  // already toggles it natively and fires change (which syncs state via
  // the handler below). Re-toggling reverts the native toggle — the card
  // looks clicked but never checks.
  card.addEventListener("click", (e: MouseEvent) => {
    const target = e.target as HTMLElement;
    // Ignore clicks on checkbox, links, and buttons
    if (
      target.matches("input, a, button") ||
      target.closest("a, button, .result-actions")
    ) {
      return;
    }

    if (checkbox) {
      // Card body click: set .checked directly + dispatch change so every
      // listener (visual state, toolbar) stays in sync. checkbox.click() is
      // unreliable here (synthetic click never dispatches on these nodes).
      checkbox.checked = !checkbox.checked;
      checkbox.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });

  // Right-click to deselect
  card.addEventListener("contextmenu", (e: MouseEvent) => {
    // Only handle right-click if card is selected
    if (checkbox && checkbox.checked) {
      e.preventDefault();
      checkbox.checked = false;
      updateCardSelectedState(card, false);
    }
  });

  // Checkbox change handler
  if (checkbox) {
    checkbox.addEventListener("change", () => {
      updateCardSelectedState(card, checkbox.checked);
    });
  }
}

/**
 * Add a result to the progressive results container with animation
 */
export function addResultToProgressive(result: SearchResult): void {
  const progressiveResults = document.getElementById(
    "progressiveResults",
  ) as HTMLElement | null;
  if (!progressiveResults) {
    console.warn("[SciTeX Search] Progressive results container not found");
    return;
  }

  // Remove loading quote if present (first result arrived)
  const loadingEl = progressiveResults.querySelector(".search-loading");
  if (loadingEl) {
    hideSearchLoading();
  }

  const resultCard = createResultCard(result);
  progressiveResults.appendChild(resultCard);

  // Setup selection handlers
  setupCardSelectionHandlers(resultCard);

  // Update toolbar state (debounced to avoid O(n²) queries)
  debouncedToolbarUpdate();

  // Animation disabled for performance - 1997 setTimeout calls was causing 75+ second lag
  // Cards now appear instantly
}

/**
 * Select or deselect all result cards
 */
export function toggleSelectAll(selectAll: boolean): void {
  document.querySelectorAll(".result-card").forEach((card) => {
    const checkbox = card.querySelector(
      ".paper-select, .paper-select-checkbox",
    ) as HTMLInputElement | null;
    if (checkbox && checkbox.checked !== selectAll) {
      // Set .checked directly, then dispatch change manually.
      // Rationale: checkbox.click() is unreliable here — the click event
      // never dispatches (no listener fires, no toggle), while trusted
      // (real mouse) clicks work fine. Direct assignment + explicit change
      // dispatch keeps per-card listeners, toolbar state, and card visual
      // state in sync deterministically.
      checkbox.checked = selectAll;
      checkbox.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
  updateToolbarState();
}
