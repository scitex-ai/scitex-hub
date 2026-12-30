/**
 * Passkeys: runs the browser's own WebAuthn dialog and posts its answer.
 *
 * A form opts in with `data-passkey-form`:
 * - "create":  options from the page (`data-passkey-options` = id of the JSON);
 * - "get":     the same, to confirm a known account;
 * - "sign-in": options fetched from the form's own address when it is used.
 *
 * The server decides everything (allauth.mfa.webauthn); this file only turns
 * its JSON into what the browser expects and the answer back into JSON.
 */

type Json = Record<string, any>;

export function fromBase64Url(text: string): Uint8Array<ArrayBuffer> {
  const base64 = text.replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
}

export function toBase64Url(buffer: ArrayBuffer): string {
  let binary = "";
  new Uint8Array(buffer).forEach((byte) => {
    binary += String.fromCharCode(byte);
  });
  return btoa(binary)
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

function withBinaryIds(credentials: Json[] | undefined): any[] {
  return (credentials ?? []).map((c) => ({ ...c, id: fromBase64Url(c.id) }));
}

export function creationOptions(json: Json): CredentialCreationOptions {
  const key = json.publicKey;
  return {
    publicKey: {
      ...key,
      challenge: fromBase64Url(key.challenge),
      user: { ...key.user, id: fromBase64Url(key.user.id) },
      excludeCredentials: withBinaryIds(key.excludeCredentials),
    },
  };
}

export function requestOptions(json: Json): CredentialRequestOptions {
  const key = json.publicKey;
  return {
    publicKey: {
      ...key,
      challenge: fromBase64Url(key.challenge),
      allowCredentials: withBinaryIds(key.allowCredentials),
    },
  };
}

/** The browser's answer in the JSON form the server reads. */
export function answerToJson(credential: PublicKeyCredential): Json {
  const answer = credential.response as any;
  const response: Json = {
    clientDataJSON: toBase64Url(answer.clientDataJSON),
  };
  if (answer.attestationObject) {
    response.attestationObject = toBase64Url(answer.attestationObject);
  } else {
    response.authenticatorData = toBase64Url(answer.authenticatorData);
    response.signature = toBase64Url(answer.signature);
    if (answer.userHandle) {
      response.userHandle = toBase64Url(answer.userHandle);
    }
  }
  return {
    id: credential.id,
    rawId: toBase64Url(credential.rawId),
    type: credential.type,
    clientExtensionResults: credential.getClientExtensionResults(),
    response,
  };
}

async function askBrowser(form: HTMLFormElement): Promise<Credential | null> {
  const kind = form.dataset.passkeyForm;
  if (kind === "sign-in") {
    const reply = await fetch(form.action, {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    if (!reply.ok) throw new Error(`passkey options: HTTP ${reply.status}`);
    const { request_options } = await reply.json();
    return navigator.credentials.get(requestOptions(request_options));
  }
  const source = document.getElementById(form.dataset.passkeyOptions ?? "");
  const options = JSON.parse(source?.textContent ?? "");
  return kind === "create"
    ? navigator.credentials.create(creationOptions(options))
    : navigator.credentials.get(requestOptions(options));
}

/** "Remember me" of the password form also counts for the passkey. */
function copyRememberMe(form: HTMLFormElement): void {
  form.querySelector('input[name="remember_me"]')?.remove();
  const box = document.querySelector<HTMLInputElement>("#remember-me");
  if (form.dataset.passkeyForm !== "sign-in" || !box?.checked) return;
  const field = document.createElement("input");
  field.type = "hidden";
  field.name = "remember_me";
  field.value = "on";
  form.appendChild(field);
}

function showError(form: HTMLFormElement, error: unknown): void {
  const box = form.querySelector<HTMLElement>("[data-passkey-error]");
  if (!box) throw error;
  const name = (error as Error | undefined)?.name;
  const texts = box.dataset;
  if (name === "NotAllowedError" || name === "AbortError") {
    box.textContent = texts.cancelled ?? "";
  } else if (name === "InvalidStateError") {
    box.textContent = texts.exists ?? "";
  } else {
    console.error("passkey:", error);
    box.textContent = texts.failed ?? "";
  }
  box.hidden = false;
}

export async function runPasskeyForm(form: HTMLFormElement): Promise<void> {
  const button = form.querySelector<HTMLButtonElement>('button[type="submit"]');
  const field = form.querySelector<HTMLInputElement>('input[name="credential"]');
  const box = form.querySelector<HTMLElement>("[data-passkey-error]");
  if (!button || !field || button.disabled) return;
  button.disabled = true;
  if (box) box.hidden = true;
  try {
    const credential = await askBrowser(form);
    field.value = JSON.stringify(
      answerToJson(credential as PublicKeyCredential),
    );
    copyRememberMe(form);
    form.submit();
  } catch (error) {
    showError(form, error);
  } finally {
    button.disabled = false;
  }
}

export function wirePasskeyForms(root: ParentNode = document): void {
  const supported = "PublicKeyCredential" in window;
  root
    .querySelectorAll<HTMLElement>("[data-passkey-unsupported]")
    .forEach((note) => {
      note.hidden = supported;
    });
  root
    .querySelectorAll<HTMLFormElement>("form[data-passkey-form]")
    .forEach((form) => {
      form.hidden = !supported;
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        void runPasskeyForm(form);
      });
    });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => wirePasskeyForms());
} else {
  wirePasskeyForms();
}
