import assert from "node:assert/strict";

const origin = process.env.HERMES_ORIGIN || "https://app.thegreathermes.us";
const username = process.env.HERMES_USERNAME || "admin";
const password = process.env.HERMES_PASSWORD;

if (!password) throw new Error("HERMES_PASSWORD is required");

async function json(path, options = {}) {
  const response = await fetch(`${origin}${path}`, {
    ...options,
    signal: AbortSignal.timeout(180_000),
  });
  const body = await response.json();
  if (!response.ok) {
    throw new Error(
      `${options.method || "GET"} ${path}: ${response.status} ${JSON.stringify(body)}`,
    );
  }
  return body;
}

const tokens = await json("/realms/hermes/protocol/openid-connect/token", {
  method: "POST",
  headers: { "content-type": "application/x-www-form-urlencoded" },
  body: new URLSearchParams({
    grant_type: "password",
    client_id: "hermes-hub-cli",
    username,
    password,
  }),
});
const headers = {
  authorization: `Bearer ${tokens.access_token}`,
  "content-type": "application/json",
};
const slug = `great-hermes-smoke-${Date.now()}`;
const tenant = await json("/api/v1/tenants", {
  method: "POST",
  headers,
  body: JSON.stringify({ slug, display_name: "Great Hermes smoke" }),
});
const tenantHeaders = { ...headers, "x-tenant-id": tenant.id };
const conversation = await json("/api/v1/conversations", {
  method: "POST",
  headers: tenantHeaders,
  body: JSON.stringify({ title: "Identity verification" }),
});

try {
  const accepted = await json(`/api/v1/conversations/${conversation.id}/chat`, {
    method: "POST",
    headers: tenantHeaders,
    body: JSON.stringify({
      message:
        "State your exact product identity in one short sentence, including your official English and Russian product names.",
    }),
  });
  let response = accepted.response;
  const deadline = Date.now() + 180_000;
  while (typeof response !== "string" && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 1_500));
    const messages = await json(
      `/api/v1/conversations/${conversation.id}/messages`,
      { headers: tenantHeaders },
    );
    response = messages.findLast((message) => message.role === "assistant")?.content;
  }
  assert.equal(
    typeof response,
    "string",
    `No assistant response after accepted chat: ${JSON.stringify(accepted)}`,
  );
  assert.match(response, /Great Hermes/i);
  assert.match(response, /Великий Гермес/i);
  console.log(JSON.stringify({ result: "ok", slug, identity_verified: true }));
} finally {
  await fetch(`${origin}/api/v1/conversations/${conversation.id}`, {
    method: "DELETE",
    headers: tenantHeaders,
    signal: AbortSignal.timeout(30_000),
  });
}
