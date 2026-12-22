import type { Metadata } from "next";
import { Suspense } from "react";
import { ShortcutHelp } from "@/components/Actions";
import { Notifier } from "@/components/Notifier";
import { Palette } from "@/components/Palette";
import { Sidebar, SidebarToggle } from "@/components/Sidebar";
import { PREFS_SCRIPT } from "@/lib/prefs";
import { SIDEBAR_SCRIPT } from "@/lib/sidebar";
import { THEME_SCRIPT } from "@/lib/theme";
import { ZOOM_SCRIPT } from "@/lib/zoom";
import "./globals.css";
import "./impact.css";
import "./feel/rooms.css";
import "./feel/evals.css";
import "./feel/shell.css";
import "./feel/pane.css";

export const metadata: Metadata = {
  title: "Zwans",
  description: "Sessions and evals for Zwans, a coding agent built from scratch.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // The theme script sets data-theme before React hydrates.
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT + PREFS_SCRIPT + SIDEBAR_SCRIPT + ZOOM_SCRIPT }} />
      </head>
      <body>
        <div className="wallpaper" aria-hidden="true" />
        {/* Before the shell: drag areas add up in page order, so one after a header would take
            the clicks meant for the header's buttons. */}
        <div className="window-strip" aria-hidden="true" />
        <div className="shell">
          {/* useSearchParams needs a Suspense boundary in a static export. */}
          <Suspense>
            <Sidebar />
          </Suspense>
          <div className="shell-main">{children}</div>
        </div>
        <SidebarToggle />
        <Suspense>
          <Palette />
          <Notifier />
        </Suspense>
        <ShortcutHelp />
      </body>
    </html>
  );
}
