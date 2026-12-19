import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AutoShorts AI — Pro Creator Studio",
  description:
    "Turn podcasts, live streams, and long videos into ready-to-post 9:16 vertical shorts locally with Whisper AI and FFmpeg.",
};

// Runs before first paint: applies the saved theme (or system preference) so the studio never flashes.
const THEME_SCRIPT = `try{var t=localStorage.getItem('autoshorts-theme');if(t!=='light'&&t!=='dark'){t=window.matchMedia('(prefers-color-scheme: light)').matches?'light':'dark'}var c=document.documentElement.classList;c.remove('dark','light');c.add(t)}catch(e){}`;

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark h-full antialiased" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="min-h-full flex flex-col bg-slate-950 text-slate-100">{children}</body>
    </html>
  );
}
