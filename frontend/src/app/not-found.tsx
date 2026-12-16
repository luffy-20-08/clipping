import React from 'react';
import Link from 'next/link';
import { Video, ArrowLeft } from 'lucide-react';

export default function NotFound() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-950 text-slate-100 p-6 font-sans">
      <div className="bg-slate-900/80 backdrop-blur-xl border border-slate-800 rounded-xl p-8 space-y-5 max-w-md w-full text-center shadow-2xl">
        <div className="w-12 h-12 rounded-xl bg-blue-600 text-white flex items-center justify-center mx-auto shadow-lg">
          <Video className="w-6 h-6" />
        </div>

        <div className="space-y-1.5">
          <span className="text-3xl font-mono font-extrabold text-blue-400">
            404
          </span>
          <h2 className="text-base font-bold text-white">Page Not Found</h2>
          <p className="text-xs text-slate-400">
            The requested local studio view does not exist on this server instance.
          </p>
        </div>

        <div className="pt-2">
          <Link
            href="/"
            className="inline-flex items-center justify-center gap-2 py-3 px-6 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-bold transition shadow-lg"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>Return to Studio</span>
          </Link>
        </div>
      </div>
    </div>
  );
}
