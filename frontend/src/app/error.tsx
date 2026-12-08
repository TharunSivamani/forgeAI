"use client";

export default function ErrorPage({ error, reset }: { error: Error; reset: () => void }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-[#0b0f14] px-6 text-center text-slate-300">
      <p className="font-display text-2xl">Something went wrong</p>
      <p className="max-w-lg text-sm text-slate-400">{error.message}</p>
      <button type="button" className="btn-forge" onClick={reset}>
        Try again
      </button>
    </div>
  );
}
