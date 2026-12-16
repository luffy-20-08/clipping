import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AutoShorts AI - 100% Free Local AI Video Clipper",
  description:
    "Turn podcasts, live streams, and long videos into viral 9:16 vertical shorts using local Whisper AI + FFmpeg. Zero cloud subscription fees.",
};

// Runs before first paint: applies the saved theme (or the system one) so the page never
// flashes the wrong colours. The toggle in the header saves the choice under this key.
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
      <body className="min-h-full flex flex-col text-slate-100">{children}</body>
    </html>
  );
}
