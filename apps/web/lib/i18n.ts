// Portal languages: English and Arabic (right-to-left). The choice is kept per browser; dir/lang follow it.
import { useEffect, useState } from "react";

export type Lang = "en" | "ar";
const KEY = "specloom.lang";

const AR: Record<string, string> = {
  "Get started": "البداية",
  Overview: "نظرة عامة",
  Learn: "تعلّم",
  Deliver: "التسليم",
  "Start a project": "ابدأ مشروعًا",
  "Projects & runs": "المشاريع والتشغيلات",
  Portfolio: "المحفظة",
  Govern: "الحوكمة",
  "Ledger & lessons": "السجل والدروس",
  "Framework health": "صحة الإطار",
  "Org Profile": "ملف المؤسسة",
  Settings: "الإعدادات",
  "Portfolio and delivery metrics": "المحفظة ومؤشرات التسليم",
  Product: "المنتج",
  Runs: "التشغيلات",
  Cost: "التكلفة",
  "Deployments / week": "عمليات النشر / أسبوع",
  "Lead time (h)": "مدة التسليم (ساعة)",
  "Change failure rate": "نسبة فشل التغييرات",
  "Time to restore (h)": "زمن الاستعادة (ساعة)",
  "Sign-off pack": "حزمة الاعتماد",
  "Best practices": "أفضل الممارسات",
  "Supported stacks": "التقنيات المدعومة",
  English: "English",
  العربية: "العربية",
};

export function getLang(): Lang {
  try {
    return (window.localStorage.getItem(KEY) as Lang) === "ar" ? "ar" : "en";
  } catch {
    return "en";
  }
}

export function applyLang(lang: Lang): void {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
}

export function setLang(lang: Lang): void {
  try {
    window.localStorage.setItem(KEY, lang);
  } catch {
    /* storage unavailable: still switch for this page */
  }
  applyLang(lang);
  window.dispatchEvent(new Event("specloom-lang"));
}

export function useLang(): { lang: Lang; t: (s: string) => string } {
  const [lang, set] = useState<Lang>("en");
  useEffect(() => {
    const update = () => {
      const l = getLang();
      applyLang(l);
      set(l);
    };
    update();
    window.addEventListener("specloom-lang", update);
    return () => window.removeEventListener("specloom-lang", update);
  }, []);
  return { lang, t: (s: string) => (lang === "ar" ? AR[s] ?? s : s) };
}
