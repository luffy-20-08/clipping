import type { Metadata } from 'next';
import { AgentProvider } from '@/components/agent/AgentContext';
import './globals.css';

export const metadata: Metadata = {
  title: { default: 'Hookline', template: '%s | Hookline' },
  description: 'An agent on your own computer that clips streams, studies your posted Reels and asks before it posts.',
};

// Settings saved before the app was renamed move to the hookline keys once, before anything reads them.
const MOVE_OLD_SETTINGS = `try{[localStorage,sessionStorage].forEach(function(s){Object.keys(s).forEach(function(k){if(k.indexOf('autoshorts')===0){var n='hookline'+k.slice(10);if(s.getItem(n)===null)s.setItem(n,s.getItem(k));s.removeItem(k)}})})}catch(e){}`;

const THEME_SCRIPT = `try{var t=localStorage.getItem('hookline-theme');if(t!=='light'&&t!=='dark'){t=matchMedia('(prefers-color-scheme: light)').matches?'light':'dark'}var c=document.documentElement.classList;c.remove('dark','light');c.add(t)}catch(e){}`;

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark h-full antialiased" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: `${MOVE_OLD_SETTINGS};${THEME_SCRIPT}` }} />
      </head>
      <body className="min-h-full flex flex-col bg-[var(--bg-canvas)] text-slate-100">
        <AgentProvider>{children}</AgentProvider>
      </body>
    </html>
  );
}
