// Single sign-on with OpenID Connect: Authorization Code + PKCE (public client, no secret in the browser).
import { api } from "@/lib/api";

export type OidcConfig = { authorization_endpoint: string; token_endpoint: string; client_id: string; scopes: string };

const KEY = "specloom.sso";

function b64url(bytes: Uint8Array): string {
  let s = "";
  bytes.forEach((b) => (s += String.fromCharCode(b)));
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function random(n = 48): string {
  const bytes = new Uint8Array(n);
  crypto.getRandomValues(bytes);
  return b64url(bytes);
}

export async function ssoConfig(): Promise<OidcConfig | null> {
  try {
    return await api<OidcConfig>("/auth/oidc/config");
  } catch {
    return null;
  }
}

export async function startSso(cfg: OidcConfig, next: string): Promise<void> {
  const verifier = random(64);
  const state = random(24);
  const challenge = b64url(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier))));
  sessionStorage.setItem(KEY, JSON.stringify({ verifier, state, next }));
  const params = new URLSearchParams({
    response_type: "code",
    client_id: cfg.client_id,
    redirect_uri: `${window.location.origin}/signin/callback`,
    scope: cfg.scopes,
    state,
    code_challenge: challenge,
    code_challenge_method: "S256",
  });
  window.location.href = `${cfg.authorization_endpoint}?${params.toString()}`;
}

/** Exchanges the code for tokens; returns the ID token (sent to the API as the bearer token) and where to go next. */
export async function finishSso(search: string): Promise<{ token: string; next: string }> {
  const saved = JSON.parse(sessionStorage.getItem(KEY) || "null");
  sessionStorage.removeItem(KEY);
  const q = new URLSearchParams(search);
  if (q.get("error")) throw new Error(q.get("error_description") || q.get("error") || "Sign-in failed");
  if (!saved || q.get("state") !== saved.state) throw new Error("Sign-in expired or was tampered with. Try again.");
  // endpoints come from the SpecLoom API (server configuration), never from anything stored in the browser
  const cfg = await ssoConfig();
  if (!cfg) throw new Error("Single sign-on is not configured on this server");
  const body = new URLSearchParams({
    grant_type: "authorization_code",
    code: q.get("code") || "",
    redirect_uri: `${window.location.origin}/signin/callback`,
    client_id: cfg.client_id,
    code_verifier: saved.verifier,
  });
  const resp = await fetch(cfg.token_endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body,
  });
  if (!resp.ok) throw new Error(`The identity provider refused the sign-in (${resp.status})`);
  const tokens = await resp.json();
  if (!tokens.id_token) throw new Error("The identity provider returned no ID token");
  return { token: tokens.id_token as string, next: safeNext(saved.next) };
}

/** Only a path on this site: "/runs/4" yes; "//evil.example", "https://…", "/\\evil" no. */
export function safeNext(next: unknown): string {
  if (typeof next !== "string" || !/^\/(?![/\\])[A-Za-z0-9\-._~!$&'()*+,;=:@%/?#]*$/.test(next)) return "/";
  return next;
}
