import React from 'react';
import { cn } from '@/lib/utils';

function Skeleton({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        'animate-pulse rounded-xl bg-slate-800/70 border border-slate-700/30',
        className
      )}
      {...props}
    />
  );
}

export { Skeleton };
