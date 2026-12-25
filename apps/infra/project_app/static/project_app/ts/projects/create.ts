// =============================================================================
// Project Creation Form Logic
// =============================================================================

(function () {
  "use strict";

  // Handle initialization type selection
  const initTypeRadios = document.querySelectorAll(
    'input[name="init_type"]',
  ) as NodeListOf<HTMLInputElement>;

  const githubUrlInput = document.getElementById(
    "github_url_input",
  ) as HTMLElement | null;
  const githubUrlField = document.getElementById(
    "github_url",
  ) as HTMLInputElement | null;

  // Helper function to extract repo name from URL
  function extractRepoNameFromUrl(url: string): string {
    if (!url) return "";
    url = url.trim();
    // Remove .git suffix
    if (url.endsWith(".git")) {
      url = url.slice(0, -4);
    }
    // Extract last part of path
    const parts = url.replace(/\/$/, "").split("/");
    return parts[parts.length - 1] || "";
  }

  // Auto-fill name from Git URL
  if (githubUrlField) {
    githubUrlField.addEventListener("blur", function (this: HTMLInputElement) {
      const url = this.value.trim();
      const nameInput = document.getElementById("name") as HTMLInputElement;
      if (url && nameInput && !nameInput.value.trim()) {
        const repoName = extractRepoNameFromUrl(url);
        if (repoName) {
          nameInput.value = repoName;
          nameInput.dispatchEvent(new Event("input"));
        }
      }
    });
  }

  initTypeRadios.forEach((radio) => {
    radio.addEventListener("change", function (this: HTMLInputElement) {
      // Hide all conditional fields
      if (githubUrlInput) githubUrlInput.style.display = "none";

      // Show import fields only for GitHub import
      if (this.value === "github") {
        if (githubUrlInput && githubUrlField) {
          githubUrlInput.style.display = "block";
          githubUrlField.setAttribute("required", "required");
        }
      } else {
        // Create new: no extra fields needed
        if (githubUrlField) githubUrlField.removeAttribute("required");
      }
    });
  });

  // =============================================================================
  // Real-time Name Availability Checking
  // =============================================================================

  let nameCheckTimeout: number | undefined;
  let nameRevision = 0;
  let isNameAvailable = false; // Track availability state
  const nameInput = document.getElementById("name") as HTMLInputElement | null;
  const availabilityDiv = document.getElementById(
    "name-availability",
  ) as HTMLElement | null;
  const availabilityIcon = document.getElementById(
    "availability-icon",
  ) as HTMLElement | null;
  const availabilityMessage = document.getElementById(
    "availability-message",
  ) as HTMLElement | null;
  const form = document.getElementById(
    "create-project-form",
  ) as HTMLFormElement | null;
  const submitButton = document.getElementById(
    "create-submit-btn",
  ) as HTMLButtonElement | null;

  function setNameAvailable(available: boolean): void {
    isNameAvailable = available;
    if (!submitButton || isSubmitting) return;
    const enabled = available && form?.dataset.missingCredentials !== "true";
    submitButton.disabled = !enabled;
  }

  function showUncheckedName(message?: string): void {
    // The creation endpoint still validates the name. Never show a green
    // checkmark for a failed lookup.
    setNameAvailable(true);
    if (availabilityDiv) availabilityDiv.hidden = false;
    if (availabilityIcon) availabilityIcon.textContent = "⚠ ";
    if (availabilityMessage) {
      availabilityMessage.dataset.state = "warning";
      availabilityMessage.textContent = message || availabilityMessage.dataset.unchecked ||
        "Could not verify this name. It will be checked when you create the project.";
    }
  }

  // Prevent form submission if name is not available
  form?.addEventListener("submit", function (e: Event) {
    // One creation per page: a second submit (double click, Enter) would
    // race the first for the same name.
    if (isSubmitting) {
      e.preventDefault();
      return;
    }
    const name = nameInput?.value.trim();
    if (!name) {
      e.preventDefault();
      nameInput?.focus();
      return;
    }
    // Enforce _app suffix for app projects
    const templateTypeEl = document.getElementById(
      "hidden-template-type",
    ) as HTMLInputElement | null;
    if (
      templateTypeEl &&
      templateTypeEl.value === "app" &&
      !(name.endsWith("_app") || name.endsWith("-app"))
    ) {
      e.preventDefault();
      nameInput?.focus();
      return;
    }
    if (form?.dataset.missingCredentials === "true") {
      e.preventDefault();
      return;
    }
    if (!isNameAvailable) {
      e.preventDefault();
      nameInput?.focus();
      return;
    }
    showCreationProgress();
  });

  // =============================================================================
  // Creation progress (hub#1273): a template project takes 20-40 s to build.
  // Show that it is working, count the seconds, say so when it runs long, and
  // block a second submit (which would race the first for the same name).
  // =============================================================================

  const progressPanel = document.getElementById(
    "create-progress",
  ) as HTMLElement | null;
  let progressTimer: number | undefined;
  const NAME_CHECK_TIMEOUT_MS = 5000;
  let isSubmitting = false;
  let idleButtonLabel = "";

  // The button itself says it is working (spinner + label), so the feedback
  // sits where the user just clicked even when the panel is below the fold.
  function setButtonBusy(busy: boolean): void {
    if (!submitButton) return;
    if (busy) {
      idleButtonLabel = submitButton.textContent || "";
      const spinner = document.createElement("span");
      spinner.className = "create-submit-spinner";
      spinner.setAttribute("aria-hidden", "true");
      submitButton.replaceChildren(
        spinner,
        document.createTextNode(
          submitButton.dataset.busyLabel || idleButtonLabel,
        ),
      );
      submitButton.disabled = true;
      submitButton.setAttribute("aria-busy", "true");
    } else {
      if (idleButtonLabel) submitButton.textContent = idleButtonLabel;
      submitButton.removeAttribute("aria-busy");
    }
  }

  function showCreationProgress(): void {
    isSubmitting = true;
    setButtonBusy(true);
    if (!progressPanel) return;
    progressPanel.hidden = false;
    progressPanel.scrollIntoView?.({ block: "nearest" });
    const seconds = document.getElementById("create-progress-seconds");
    const detail = document.getElementById("create-progress-detail");
    const slowAfter = Number(progressPanel.dataset.slowAfterSeconds || "90");
    // Plain step texts, one after another; the last one stays until the
    // server answers. A plain POST cannot report its real step, so these
    // follow the usual order of the work at its usual pace.
    const steps = (progressPanel.dataset.steps || "")
      .split("|")
      .map((step) => step.trim())
      .filter(Boolean);
    const stepSeconds = Number(progressPanel.dataset.stepSeconds || "3") || 3;
    if (detail && steps.length) detail.textContent = steps[0];
    const started = Date.now();
    progressTimer = window.setInterval(() => {
      const elapsed = Math.floor((Date.now() - started) / 1000);
      if (seconds) seconds.textContent = String(elapsed);
      if (elapsed >= slowAfter && detail && progressPanel.dataset.slowMessage) {
        detail.textContent = progressPanel.dataset.slowMessage;
      } else if (detail && steps.length) {
        const index = Math.min(
          Math.floor(elapsed / stepSeconds),
          steps.length - 1,
        );
        detail.textContent = steps[index];
      }
    }, 1000);
  }

  // Back/forward cache restores the page mid-"Creating": reset it.
  window.addEventListener("pageshow", (event: PageTransitionEvent) => {
    if (!event.persisted) return;
    window.clearInterval(progressTimer);
    isSubmitting = false;
    if (progressPanel) progressPanel.hidden = true;
    setButtonBusy(false);
    nameInput?.dispatchEvent(new Event("input"));
  });

  nameInput?.addEventListener("input", function (this: HTMLInputElement) {
    const name = this.value;

    // Clearing the debounce timer cannot cancel an already running check.
    // Invalidate even when clearing the field or switching templates.
    const revision = ++nameRevision;
    clearTimeout(nameCheckTimeout);
    setNameAvailable(false);
    this.removeAttribute("aria-invalid");
    if (!name) {
      if (availabilityDiv) availabilityDiv.hidden = true;
      if (availabilityMessage) availabilityMessage.textContent = "";
      if (availabilityIcon) availabilityIcon.textContent = "";
      return;
    }

    // Check the exact value that the browser will submit, before looking
    // up availability. Trimming here would validate a different name.
    const tplTypeEl = document.getElementById(
      "hidden-template-type",
    ) as HTMLInputElement | null;
    let warning = "";
    if (this.validity.patternMismatch) {
      warning = /\s/.test(name)
        ? availabilityMessage?.dataset.spaces || "Remove spaces or use hyphens instead."
        : availabilityMessage?.dataset.format || "Use a name like sleep-study or study_1.";
    } else if (
      tplTypeEl?.value === "app" &&
      !(name.endsWith("_app") || name.endsWith("-app"))
    ) {
      warning = availabilityMessage?.dataset.suffix || "App names must end with _app or -app.";
    }
    if (warning) {
      if (availabilityDiv) availabilityDiv.hidden = false;
      this.setAttribute("aria-invalid", "true");
      const warnIcon =
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16"><path fill="#d29922" d="M6.457 1.047c.659-1.234 2.427-1.234 3.086 0l6.082 11.378A1.75 1.75 0 0 1 14.082 15H1.918a1.75 1.75 0 0 1-1.543-2.575ZM8 5a.75.75 0 0 0-.75.75v2.5a.75.75 0 0 0 1.5 0v-2.5A.75.75 0 0 0 8 5Zm0 9a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"></path></svg>';
      if (availabilityIcon) availabilityIcon.innerHTML = warnIcon;
      if (availabilityMessage) {
        availabilityMessage.textContent = warning;
        availabilityMessage.dataset.state = "warning";
      }
      return;
    }

    // Show checking state
    if (availabilityDiv) availabilityDiv.hidden = false;
    if (availabilityIcon) availabilityIcon.textContent = "⏳";
    if (availabilityMessage) {
      availabilityMessage.textContent = availabilityMessage.dataset.checking || "Checking availability...";
      availabilityMessage.dataset.state = "checking";
    }

    // Debounce: wait 500ms after user stops typing
    nameCheckTimeout = window.setTimeout(async () => {
      try {
        const projectTypeEl = document.getElementById(
          "hidden-project-type",
        ) as HTMLInputElement | null;
        const projectType = projectTypeEl?.value || "local";
        const response = await fetch(
          `/api/project/check-name/?name=${encodeURIComponent(name)}&project_type=${encodeURIComponent(projectType)}`,
          // No answer must not keep the button locked: the server checks again.
          { signal: AbortSignal.timeout(NAME_CHECK_TIMEOUT_MS) },
        );
        if (!response.ok) throw new Error("Name check failed");
        const data = await response.json();
        if (revision !== nameRevision || isSubmitting) return;

        if (typeof data?.available !== "boolean" || typeof data.message !== "string") {
          showUncheckedName();
          return;
        }
        if (data.available && data.unchecked) {
          showUncheckedName(data.message);
          return;
        }
        setNameAvailable(data.available);
        if (isNameAvailable) {
          const checkIcon =
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16" class="octicon octicon-16"><path fill="#28a745" d="M13.78 4.22a.75.75 0 0 1 0 1.06l-7.25 7.25a.75.75 0 0 1-1.06 0L2.22 9.28a.751.751 0 0 1 .018-1.042.751.751 0 0 1 1.042-.018L6 10.94l6.72-6.72a.75.75 0 0 1 1.06 0Z"></path></svg>';
          if (availabilityIcon) availabilityIcon.innerHTML = checkIcon;
          if (availabilityMessage) {
            availabilityMessage.textContent = " " + data.message;
            availabilityMessage.dataset.state = "available";
          }
        } else {
          this.setAttribute("aria-invalid", "true");
          const xIcon =
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16" class="octicon octicon-16"><path fill="#dc3545" d="M3.72 3.72a.75.75 0 0 1 1.06 0L8 6.94l3.22-3.22a.749.749 0 0 1 1.275.326.749.749 0 0 1-.215.734L9.06 8l3.22 3.22a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215L8 9.06l-3.22 3.22a.751.751 0 0 1-1.042-.018.751.751 0 0 1-.018-1.042L6.94 8 3.72 4.78a.75.75 0 0 1 0-1.06Z"></path></svg>';
          if (availabilityIcon) availabilityIcon.innerHTML = xIcon;
          if (availabilityMessage) {
            availabilityMessage.textContent = " " + data.message;
            availabilityMessage.dataset.state = "taken";
          }
        }
      } catch {
        if (revision !== nameRevision || isSubmitting) return;
        showUncheckedName();
      }
    }, 500);
  });

  // A form the server sent back (a failed creation keeps the user's input)
  // arrives with a name already typed: check it, so the button reflects it.
  if (nameInput) {
    nameInput.dispatchEvent(new Event("input"));
  }

  // =============================================================================
  // Template Selection
  // =============================================================================

  // Show template details on selection change
  (
    document.getElementById("template_select") as HTMLSelectElement
  )?.addEventListener("change", function (this: HTMLSelectElement) {
    // Hide all template details
    document
      .querySelectorAll(".template-details")
      .forEach((el: Element) => ((el as HTMLElement).style.display = "none"));
    // Show selected template details
    const selectedId = this.value;
    const detailsEl = document.querySelector(
      `.template-details[data-template-id="${selectedId}"]`,
    ) as HTMLElement;
    if (detailsEl) {
      detailsEl.style.display = "block";
    }
  });

  // Show first template details by default when checkbox is checked
  (
    document.getElementById("initialize_template") as HTMLInputElement
  )?.addEventListener("change", function (this: HTMLInputElement) {
    if (this.checked && document.getElementById("template_select")) {
      const firstTemplateId = (
        document.getElementById("template_select") as HTMLSelectElement
      ).value;
      const detailsEl = document.querySelector(
        `.template-details[data-template-id="${firstTemplateId}"]`,
      ) as HTMLElement;
      if (detailsEl) {
        detailsEl.style.display = "block";
      }
    }
  });

  // =============================================================================
  // Prevent Autofill of Repository Name
  // =============================================================================

  // Aggressive autofill prevention for repository name field
  // Multiple strategies to prevent username from autofilling into repo name
  if (nameInput) {
    // Strategy 1: Make it readonly initially (browsers don't autofill readonly fields)
    nameInput.setAttribute("readonly", "readonly");

    // Strategy 2: Clear any autofilled value immediately
    const clearAutofill = function () {
      // Check if the field was autofilled (common indicator: the value matches username)
      // We clear it to prevent unwanted autofill
      if (
        nameInput &&
        nameInput.value &&
        nameInput.matches(":-webkit-autofill")
      ) {
        nameInput.value = "";
        nameInput.dispatchEvent(new Event("input"));
      }
    };

    // Run clear check multiple times as browsers autofill at different moments
    setTimeout(clearAutofill, 50);
    setTimeout(clearAutofill, 100);
    setTimeout(clearAutofill, 200);

    // Strategy 3: Remove readonly when user interacts
    nameInput.addEventListener(
      "focus",
      function () {
        if (nameInput) nameInput.removeAttribute("readonly");
      },
      { once: true },
    );

    nameInput.addEventListener(
      "click",
      function () {
        if (nameInput) nameInput.removeAttribute("readonly");
      },
      { once: true },
    );

    // Strategy 4: Also remove readonly after delay to allow interaction
    setTimeout(function () {
      if (nameInput) nameInput.removeAttribute("readonly");
    }, 500);
  }
})(); // End of IIFE
