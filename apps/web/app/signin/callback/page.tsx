"use client";

import { useEffect, useState } from "react";
import { api, Me, setToken } from "@/lib/api";
import { finishSso, safeNext } from "@/lib/sso";

/** Single sign-on lands here: exchange the code (PKCE), keep the ID token for this tab, continue. */
export default function SsoCallback() {
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    finishSso(window.location.search)
      .then(async ({ token, next }) => {
        setToken(token);
        await api<Me>("/auth/me");
        const target = new URL(safeNext(next), window.location.origin);
        window.location.replace(target.origin === window.location.origin ? target.pathname + target.search : "/");
      })
      .catch((e: Error) => {
        setToken(null);
        setError(e.message);
      });
  }, []);

  return (
    <div style={{ maxWidth: 520, margin: "4rem auto" }} className="card stack">
      <h1>Signing you in…</h1>
      {error ? (
        <>
          <div className="alert alert-err">{error}</div>
          <a className="btn" href="/signin">Back to sign in</a>
        </>
      ) : (
        <p className="muted">Checking your company account. This takes a second.</p>
      )}
    </div>
  );
}
