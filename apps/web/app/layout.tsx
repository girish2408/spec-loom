import type { Metadata } from "next";
import Nav from "@/components/Nav";
import TopBar from "@/components/TopBar";
import "./globals.css";

export const metadata: Metadata = {
  title: "SpecLoom — spec-driven autonomous delivery",
  description: "Idea in, corporate-grade product out. Spec first, contracts frozen, every platform built in parallel.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="shell">
          <aside className="sidebar">
            <div className="brand">
              <div className="brand-mark" aria-hidden>
                SL
              </div>
              <div>
                SpecLoom
                <small>Spec-driven delivery</small>
              </div>
            </div>
            <Nav />
            <div className="sidebar-foot">v0.3 · enterprise preview</div>
          </aside>
          <main className="main">
            <TopBar />
            {children}
          </main>
        </div>
      </body>
    </html>
  );
}
