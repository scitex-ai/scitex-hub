/**
 * passkeys.ts: the page's JSON becomes what the browser expects, the browser's
 * answer becomes the JSON the server reads, and a refusal is shown in words.
 *
 * jsdom has no WebAuthn, so these tests give the page a small object in its
 * place; the ceremony itself is tested against the real server code in
 * tests/apps/auth_app/test_passkeys.py.
 */

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import {
  answerToJson,
  creationOptions,
  fromBase64Url,
  requestOptions,
  runPasskeyForm,
  toBase64Url,
  wirePasskeyForms,
} from "../../../apps/infra/auth_app/static/auth_app/ts/passkeys";

const bytes = (...values: number[]) => new Uint8Array(values).buffer;

function answer() {
  return {
    id: "AQI",
    rawId: bytes(1, 2),
    type: "public-key",
    getClientExtensionResults: () => ({}),
    response: {
      clientDataJSON: bytes(3),
      authenticatorData: bytes(4),
      signature: bytes(5),
      userHandle: bytes(6),
    },
  } as unknown as PublicKeyCredential;
}

function setBrowser(get: (options: any) => Promise<unknown>) {
  (window as any).PublicKeyCredential = class {};
  Object.defineProperty(navigator, "credentials", {
    configurable: true,
    value: { get },
  });
}

function getForm(): { form: HTMLFormElement; posted: string[] } {
  document.body.innerHTML = `
    <script id="opts" type="application/json">{"publicKey":{"challenge":"AQID","rpId":"hub.example"}}</script>
    <form data-passkey-form="get" data-passkey-options="opts" hidden>
      <input type="hidden" name="credential">
      <button type="submit">go</button>
      <p data-passkey-error data-cancelled="cancelled" data-exists="exists" data-failed="failed" hidden></p>
    </form>`;
  const form = document.querySelector("form") as HTMLFormElement;
  const posted: string[] = [];
  form.submit = () => {
    posted.push(
      form.querySelector<HTMLInputElement>('input[name="credential"]')!.value,
    );
  };
  return { form, posted };
}

describe("passkeys", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  afterEach(() => {
    delete (window as any).PublicKeyCredential;
  });

  it("round-trips base64url with the url-safe characters", () => {
    // Arrange
    const text = "-_8A_w";
    // Act
    const back = toBase64Url(fromBase64Url(text).buffer);
    // Assert
    expect(back).toBe(text);
  });

  it("gives the browser binary ids when creating", () => {
    // Arrange
    const json = {
      publicKey: {
        challenge: "AQID",
        user: { id: "BA", name: "a" },
        excludeCredentials: [{ id: "BQ", type: "public-key" }],
      },
    };
    // Act
    const key = creationOptions(json).publicKey!;
    // Assert
    expect([
      Array.from(key.challenge as Uint8Array),
      Array.from(key.user.id as Uint8Array),
      Array.from(key.excludeCredentials![0].id as Uint8Array),
    ]).toEqual([[1, 2, 3], [4], [5]]);
  });

  it("asks for any passkey when the page names none", () => {
    // Arrange
    const json = { publicKey: { challenge: "AQID", rpId: "hub.example" } };
    // Act
    const key = requestOptions(json).publicKey!;
    // Assert
    expect(key.allowCredentials).toEqual([]);
  });

  it("writes the answer as the server reads it", () => {
    // Arrange
    const credential = answer();
    // Act
    const json = answerToJson(credential);
    // Assert
    expect(json).toEqual({
      id: "AQI",
      rawId: "AQI",
      type: "public-key",
      clientExtensionResults: {},
      response: {
        clientDataJSON: "Aw",
        authenticatorData: "BA",
        signature: "BQ",
        userHandle: "Bg",
      },
    });
  });

  it("posts the answer", async () => {
    // Arrange
    setBrowser(async () => answer());
    const { form, posted } = getForm();
    // Act
    await runPasskeyForm(form);
    // Assert
    expect(JSON.parse(posted[0]).rawId).toBe("AQI");
  });

  it("says so when the person cancels", async () => {
    // Arrange
    setBrowser(async () => {
      throw new DOMException("no", "NotAllowedError");
    });
    const { form } = getForm();
    // Act
    await runPasskeyForm(form);
    // Assert
    const box = form.querySelector<HTMLElement>("[data-passkey-error]")!;
    expect([box.hidden, box.textContent]).toEqual([false, "cancelled"]);
  });

  it("can be tried again after a cancel", async () => {
    // Arrange
    setBrowser(async () => {
      throw new DOMException("no", "NotAllowedError");
    });
    const { form } = getForm();
    // Act
    await runPasskeyForm(form);
    // Assert
    expect(form.querySelector("button")!.disabled).toBe(false);
  });

  it("shows the form where the browser has passkeys", () => {
    // Arrange
    setBrowser(async () => answer());
    const { form } = getForm();
    // Act
    wirePasskeyForms();
    // Assert
    expect(form.hidden).toBe(false);
  });

  it("keeps the form hidden where it has none", () => {
    // Arrange
    const { form } = getForm();
    // Act
    wirePasskeyForms();
    // Assert
    expect(form.hidden).toBe(true);
  });
});
