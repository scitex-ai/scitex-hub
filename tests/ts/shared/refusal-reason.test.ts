import { describe, expect, it } from "vitest";
import { refusalReason } from "../../../static/shared/ts/components/workspace-viewer/viewers/refusal";

describe("why the server refused", () => {
  it.each([
    [JSON.stringify({ success: false, error: "This file has not been checked yet." }), "This file has not been checked yet."],
    [JSON.stringify({ message: "Too large" }), "Too large"],
    [JSON.stringify({ error: { code: 1 } }), "HTTP 403"],
    ["null", "HTTP 403"],
    ["<html>proxy page</html>", "HTTP 403"],
    ["", "HTTP 403"],
  ])("%s", async (body, reason) => {
    expect(await refusalReason(new Response(body, { status: 403 }))).toBe(reason);
  });
});
