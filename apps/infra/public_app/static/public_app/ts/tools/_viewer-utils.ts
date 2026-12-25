/**
 * Viewer Utilities - Shared utility functions for image viewer
 *
 * Responsibilities:
 * - DOM element manipulation (setText, setStyle, show/hide)
 * - File size formatting
 * - Drawings read from files
 *
 * Extracted from image-viewer.ts for reuse.
 */
import DOMPurify from 'dompurify';


/**
 * Format file size in human-readable format
 */
export function formatFileSize(bytes: number): string {
    if (bytes === 0) return '0 Bytes';
    const k = 1024;
    const sizes = ['Bytes', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return Math.round((bytes / Math.pow(k, i)) * 100) / 100 + ' ' + sizes[i];
}

/** An SVG file as a drawing: its shapes and styles, without scripts, handlers or outside parts. */
export function drawing(svg: string): DocumentFragment {
    const drawn = DOMPurify.sanitize(svg, {
        USE_PROFILES: { svg: true, svgFilters: true },
        ADD_TAGS: ['use'], // plots draw their letters and markers with it
        RETURN_DOM_FRAGMENT: true,
    });
    drawn.querySelectorAll('use').forEach((part) => {
        const from = ['href', 'xlink:href'].map((name) => part.getAttribute(name) ?? '#');
        if (!from.every((address) => address.startsWith('#'))) part.remove();
    });
    return drawn;
}

/**
 * Set text content of element by ID
 */
export function setText(id: string, text: string): void {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
}

/**
 * Set style property of element by ID
 */
export function setStyle(id: string, prop: string, value: string): void {
    const el = document.getElementById(id);
    if (el) (el.style as any)[prop] = value;
}

/**
 * Show element by ID (set display to '')
 */
export function showElement(id: string): void {
    const el = document.getElementById(id);
    if (el) el.style.display = '';
}

/**
 * Hide element by ID (set display to 'none')
 */
export function hideElement(id: string): void {
    const el = document.getElementById(id);
    if (el) el.style.display = 'none';
}
