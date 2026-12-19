import assert from "node:assert/strict";
import { createPublicKey, randomUUID, verify } from "node:crypto";

// A pod reaches Keycloak by its service name, while OIDC advertises the public issuer.
const issuer = process.env.JWT_ISSUER || "http://localhost:8090/realms/rsoi";
const realmUrl = process.env.KEYCLOAK_URL
  ? `${process.env.KEYCLOAK_URL.replace(/\/+$/, "")}/realms/rsoi`
  : issuer;
const client = "hotel-booking";
const username = "testuser";

async function request(url, body) {
  const response = await fetch(url, {
    method: body ? "POST" : "GET",
    body,
    redirect: "error",
    signal: AbortSignal.timeout(10_000),
  });
  assert(response.ok, `Keycloak вернул HTTP ${response.status}`);
  return response.json();
}

async function checkServices(accessToken) {
  const targets = [
    ["Gateway", process.env.SERVICE_URL || "http://127.0.0.1:8080", "/api/v1/hotels", 200],
    ["Reservation", process.env.RESERVATION_URL || "http://127.0.0.1:8070", "/internal/v1/hotels", 200],
    ["Loyalty", process.env.LOYALTY_URL || "http://127.0.0.1:8050", "/internal/v1/loyalty", 200],
    // A random UUID checks access without creating or changing any payments.
    ["Payment", process.env.PAYMENT_URL || "http://127.0.0.1:8060", `/internal/v1/payments/${randomUUID()}`, 404],
  ];
  for (const [service, base, path, expected] of targets) {
    const url = base.replace(/\/+$/, "") + path;
    for (const [token, status] of [[null, 401], [accessToken, expected]]) {
      const response = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        redirect: "error",
        signal: AbortSignal.timeout(10_000),
      });
      await response.body?.cancel();
      assert.equal(response.status, status, `${service} ожидался HTTP ${status}, получен ${response.status}`);
    }
    console.log(`${service} — без токена 401, с токеном ${expected}`);
  }
}

async function checkToken() {
  const { KEYCLOAK_CLIENT_SECRET: secret, KEYCLOAK_TEST_PASSWORD: password } = process.env;
  assert(secret && password, "Задайте KEYCLOAK_CLIENT_SECRET и KEYCLOAK_TEST_PASSWORD в .env");

  const oidc = await request(`${realmUrl}/.well-known/openid-configuration`);
  const canonical = `${issuer}/protocol/openid-connect`;
  const base = `${realmUrl}/protocol/openid-connect`;
  assert(oidc.issuer === issuer, "Неверный issuer в конфигурации OIDC");
  assert(oidc.token_endpoint === `${canonical}/token`, "Неверный адрес получения токена");
  assert(oidc.jwks_uri === `${canonical}/certs`, "Неверный адрес JWKS");

  const { access_token } = await request(`${base}/token`, new URLSearchParams({
    grant_type: "password", client_id: client, client_secret: secret,
    username, password, scope: "openid profile email",
  }));
  assert(typeof access_token === "string", "В ответе нет access_token");
  const parts = access_token.split(".");
  assert(parts.length === 3 && parts.every(Boolean), "Неверный формат JWT");
  const [header, payload, signature] = parts;
  const { alg, kid } = JSON.parse(Buffer.from(header, "base64url"));
  assert(alg === "RS256" && kid, "Ожидается подпись RS256 с идентификатором ключа");

  const { keys } = await request(`${base}/certs`);
  const jwk = keys.find(k => k.kid === kid && k.use === "sig" && k.kty === "RSA" && k.alg === alg);
  assert(jwk, "Ключ подписи не найден в JWKS");
  const key = createPublicKey({ key: jwk, format: "jwk" });
  assert(verify("RSA-SHA256", Buffer.from(`${header}.${payload}`), key, Buffer.from(signature, "base64url")),
    "Неверная подпись JWT");

  const { iss, aud, exp, sub, preferred_username } = JSON.parse(Buffer.from(payload, "base64url"));
  assert(iss === issuer, "Неверный issuer в JWT");
  assert([aud].flat().includes(client), "Неверная аудитория JWT");
  assert(typeof sub === "string" && sub && preferred_username === username, "Неверный пользователь JWT");
  const now = Math.floor(Date.now() / 1000);
  assert(Number.isInteger(exp) && exp > now, "Срок действия JWT истёк или отсутствует");
  console.log(`JWT для ${username} проверен по JWKS (RS256, aud=${client}). Осталось ${exp - now} с.`);
  if (process.argv.includes("--services")) await checkServices(access_token);
}

checkToken().catch(error => {
  console.error(error instanceof assert.AssertionError ? error.message : "Не удалось получить или проверить JWT");
  process.exitCode = 1;
});
