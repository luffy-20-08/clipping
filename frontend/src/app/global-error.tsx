'use client';

import { useEffect } from 'react';
import { errorText } from '@/lib/errors';

/** Last resort: the whole app failed to draw. It has no app styles, so it brings its own. */
export default function GlobalError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <html lang="en">
      <body style={{ margin: 0, minHeight: '100vh', display: 'grid', placeItems: 'center', background: '#16181a', color: '#f2f3f4', fontFamily: 'system-ui, sans-serif' }}>
        <title>Hookline stopped working</title>
        <main role="alert" style={{ maxWidth: 560, padding: 24 }}>
          <h1 style={{ margin: 0 }}>Hookline stopped working</h1>
          <p style={{ overflowWrap: 'anywhere' }}>{errorText(error)}</p>
          <p>Your clips and running jobs are not affected.</p>
          <button type="button" onClick={() => retry()} style={{ padding: '12px 20px', border: 0, borderRadius: 8, background: '#ffc20e', color: '#16181a', font: 'inherit', fontWeight: 700, cursor: 'pointer' }}>
            Load it again
          </button>
        </main>
      </body>
    </html>
  );
}
