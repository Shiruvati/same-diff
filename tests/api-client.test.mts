import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { api, ApiClientError } from "../src/lib/api.ts";

describe("Same Diff typed API client", () => {
  it("parses structured FastAPI errors with request_id and retryability", async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = (async () =>
      new Response(
        JSON.stringify({
          error: {
            code: "CASE_NOT_EXECUTABLE",
            message: "Case 01 is manual verification only.",
            request_id: "req-abc123",
            retryable: false,
          },
        }),
        {
          status: 400,
          headers: {
            "content-type": "application/json",
            "x-request-id": "req-abc123",
          },
        }
      )) as typeof fetch;

    try {
      await assert.rejects(
        () =>
          api.runReplay({
            case_id: "01",
            control_variant: "paired",
            repeat_count: 1,
          }),
        (err: unknown) => {
          assert(err instanceof ApiClientError);
          assert.equal(err.status, 400);
          assert.equal(err.code, "CASE_NOT_EXECUTABLE");
          assert.equal(err.requestId, "req-abc123");
          assert.equal(err.retryable, false);
          return true;
        }
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it("handles non-JSON upstream errors cleanly without crashing", async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = (async () =>
      new Response("<html>502 Bad Gateway</html>", {
        status: 502,
        headers: { "content-type": "text/html", "x-request-id": "req-html" },
      })) as typeof fetch;

    try {
      await assert.rejects(
        () => api.health(),
        (err: unknown) => {
          assert(err instanceof ApiClientError);
          assert.equal(err.status, 502);
          assert.equal(err.code, "NON_JSON_UPSTREAM_ERROR");
          assert.equal(err.retryable, true);
          return true;
        }
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it("builds safe export download URLs without exposing credentials", () => {
    const url = api.exportDownloadUrl("exp-emp-12345", "markdown", "safe");
    assert.equal(
      url,
      "/api/experiments/exp-emp-12345/export?format=markdown&mode=safe&preview=false"
    );
  });
});
