import Link from 'next/link';

export default function NotFound() {
  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <div className="plate w-full max-w-xl rounded-xl p-8 sm:p-10">
        <h1 className="sign-type text-4xl leading-[1.05]">There is no page here</h1>
        <p className="mt-3">The address may be old. Everything is reachable from the overview.</p>
        <Link href="/" className="btn btn-main mt-6">Go to the overview</Link>
      </div>
    </main>
  );
}
