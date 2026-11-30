"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { setLang, useLang } from "@/lib/i18n";

const LINKS = [
  { section: "Get started" },
  { href: "/", label: "Overview", icon: "◎" },
  { href: "/learn", label: "Learn", icon: "📘" },
  { section: "Deliver" },
  { href: "/new", label: "Start a project", icon: "＋" },
  { href: "/projects", label: "Projects & runs", icon: "▦" },
  { href: "/portfolio", label: "Portfolio", icon: "📊" },
  { section: "Govern" },
  { href: "/governance", label: "Ledger & lessons", icon: "📒" },
  { href: "/evolution", label: "Framework health", icon: "🌱" },
  { href: "/practices", label: "Best practices", icon: "✔" },
  { href: "/org", label: "Org Profile", icon: "🏛" },
  { href: "/settings", label: "Settings", icon: "⚙" },
] as const;

export default function Nav() {
  const path = usePathname();
  const { lang, t } = useLang();
  return (
    <nav className="nav" aria-label="Main">
      {LINKS.map((item, i) =>
        "section" in item ? (
          <div key={i} className="nav-section">
            {t(item.section)}
          </div>
        ) : (
          <Link
            key={item.href}
            href={item.href}
            className={(item.href === "/" ? path === "/" : path.startsWith(item.href)) ? "active" : ""}
          >
            <span aria-hidden>{item.icon}</span>
            {t(item.label)}
          </Link>
        ),
      )}
      <button className="btn" style={{ marginTop: "1rem" }} onClick={() => setLang(lang === "ar" ? "en" : "ar")}
        aria-label="Switch language">
        {lang === "ar" ? "English" : "العربية"}
      </button>
    </nav>
  );
}
