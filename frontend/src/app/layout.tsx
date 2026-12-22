import type { Metadata } from 'next';
import { AgentProvider } from '@/components/agent/AgentContext';
import './globals.css';

export const metadata: Metadata = {
  title: { default: 'Hookline', template: '%s | Hookline' },
  description: 'An agent on your own computer that clips streams, studies your posted Reels and asks before it posts.',
};

const THEME_SCRIPT = `try{var t=localStorage.getItem('autoshorts-theme');if(t!=='light'&&t!=='dark'){t=matchMedia('(prefers-color-scheme: light)').matches?'light':'dark'}var c=document.documentElement.classList;c.remove('dark','light');c.add(t)}catch(e){}`;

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
      <body className="min-h-full flex flex-col bg-[var(--bg-canvas)] text-slate-100">
        <AgentProvider>{children}</AgentProvider>
      </body>
    </html>
  );
}
