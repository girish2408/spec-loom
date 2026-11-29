"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api, Me, Meta, setToken } from "@/lib/api";

/** Who is signed in, plus loud warnings for any setting a security review would flag. */
export default function TopBar() {
  const path = usePathname();
  const [me, setMe] = useState<Me | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);

  useEffect(() => {
    if (path.startsWith("/signin")) return;
    api<Me>("/auth/me").then(setMe).catch(() => setMe(null));
    api<Meta>("/meta").then(setMeta).catch(() => setMeta(null));
  }, [path]);

  if (path.startsWith("/signin")) return null;
  const warnings: string[] = [];
  if (meta?.auth_mode === "none") warnings.push("Sign-in is off (SPECLOOM_AUTH=none) — use only on your own machine.");
  if (meta && !meta.sandbox.secure) warnings.push("Tasks run without container sandboxes (SPECLOOM_SANDBOX=local) — development only.");
  if (meta && !meta.worker_online) warnings.push("No worker is online — runs cannot start. Ask your admin to start the worker.");

  return (
    <div style={{ marginBottom: "1rem" }}>
      {warnings.map((w) => (
        <div key={w} className="alert alert-err small" style={{ marginBottom: "0.4rem" }}>
          ⚠ {w}
        </div>
      ))}
      <div className="row small muted" style={{ justifyContent: "flex-end" }}>
        {me && (
          <>
            <span>
              Signed in as <b>{me.subject}</b>
              {me.tenancy === "multi" && <> · <b>{me.tenant_name || me.tenant}</b></>}
            </span>
            {me.roles.map((r) => (
              <span key={r} className="badge">
                {r}
              </span>
            ))}
            {me.roles.includes("admin") && <Link href="/audit">Audit log</Link>}
            {me.mode === "token" && (
              <button
                className="btn"
                onClick={() => {
                  setToken(null);
                  window.location.href = "/signin";
                }}
              >
                Sign out
              </button>
            )}
          </>
        )}
      </div>
    </div>
  );
}
