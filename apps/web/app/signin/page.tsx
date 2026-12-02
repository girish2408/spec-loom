"use client";

import { useEffect, useState } from "react";
import { api, ApiError, Me, setToken } from "@/lib/api";
import { OidcConfig, ssoConfig, startSso } from "@/lib/sso";

export default function SignIn() {
  const [token, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sso, setSso] = useState<OidcConfig | null>(null);

  useEffect(() => {
    ssoConfig().then(setSso);
  }, []);

  useEffect(() => {
    // `specloom start` opens /signin#token=… — the fragment never reaches a server log
    const fromLink = new URLSearchParams(window.location.hash.slice(1)).get("token");
    if (fromLink) {
      history.replaceState(null, "", window.location.pathname + window.location.search);
      void submit(fromLink);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function submit(value?: string) {
    setError(null);
    setToken((value ?? token).trim());
    try {
      let me = await api<Me>("/auth/me");
      if (me.subject === "bootstrap-admin") {
        // The setup token is single-use: swap it for a personal admin token, which is what gets stored.
        const minted = await api<{ token: string }>("/auth/bootstrap", { method: "POST", body: JSON.stringify({ subject: "admin" }) });
        setToken(minted.token);
        me = await api<Me>("/auth/me");
      }
      const next = new URLSearchParams(window.location.search).get("next") || "/";
      window.location.href = next.startsWith("/") ? next : "/";
      return me;
    } catch (e) {
      setToken(null);
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  return (
    <div style={{ maxWidth: 520, margin: "4rem auto" }} className="card stack">
      <h1>Sign in to SpecLoom</h1>
      <p className="muted">
        Paste the personal access token your SpecLoom admin gave you. It starts with <code>slt_</code> and is kept only
        for this browser tab. If your company uses single sign-on, open SpecLoom through the SSO address instead.
      </p>
      <p className="muted small">
        <b>Running SpecLoom on your own computer?</b> Run <code>specloom signin</code> in a terminal and open the link
        it prints — it signs you in as the admin.
      </p>
      {error && <div className="alert alert-err">{error}</div>}
      {sso && (
        <>
          <button className="btn btn-primary btn-lg"
            onClick={() => startSso(sso, new URLSearchParams(window.location.search).get("next") || "/")}>
            Sign in with your company account
          </button>
          <p className="muted small">Or, for automation and service accounts, use an access token:</p>
        </>
      )}
      <label className="field">
        <span>Access token</span>
        <input type="text" value={token} onChange={(e) => setValue(e.target.value)} placeholder="slt_…" autoComplete="off" />
      </label>
      <button className="btn btn-primary btn-lg" onClick={() => submit()} disabled={!token.trim()}>
        Sign in
      </button>
    </div>
  );
}
