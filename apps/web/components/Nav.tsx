"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { section: "Get started" },
  { href: "/", label: "Overview", icon: "◎" },
  { href: "/learn", label: "Learn", icon: "📘" },
  { section: "Deliver" },
  { href: "/new", label: "Start a project", icon: "＋" },
  { href: "/projects", label: "Projects & runs", icon: "▦" },
  { section: "Govern" },
  { href: "/governance", label: "Ledger & lessons", icon: "📒" },
  { href: "/evolution", label: "Framework health", icon: "🌱" },
  { href: "/org", label: "Org Profile", icon: "🏛" },
  { href: "/settings", label: "Settings", icon: "⚙" },
] as const;

export default function Nav() {
  const path = usePathname();
  return (
    <nav className="nav" aria-label="Main">
      {LINKS.map((item, i) =>
        "section" in item ? (
          <div key={i} className="nav-section">
            {item.section}
          </div>
        ) : (
          <Link
            key={item.href}
            href={item.href}
            className={(item.href === "/" ? path === "/" : path.startsWith(item.href)) ? "active" : ""}
          >
            <span aria-hidden>{item.icon}</span>
            {item.label}
          </Link>
        ),
      )}
    </nav>
  );
}
