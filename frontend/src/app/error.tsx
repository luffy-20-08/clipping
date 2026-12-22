'use client';

import { useEffect } from 'react';
import Link from 'next/link';

export default function PageError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <div role="alert" className="plate w-full max-w-xl rounded-xl p-8 sm:p-10">
        <h1 className="sign-type text-4xl leading-[1.05]">This page stopped working</h1>
        <p className="mt-3 break-words">{error.message || 'The browser gave no reason.'}</p>
        <p className="mt-2">Your clips and running jobs are not affected.</p>
        <div className="mt-6 flex flex-wrap gap-3">
          <button type="button" onClick={() => retry()} className="btn btn-main">Load it again</button>
          <Link href="/" className="btn btn-line">Go to the overview</Link>
        </div>
      </div>
    </main>
  );
}
