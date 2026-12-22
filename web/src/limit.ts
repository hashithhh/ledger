// Share slots across overlapping loads when the reader switches views.
export function limit(max: number) {
  const waiting: (() => void)[] = [];
  let active = 0;
  return async function schedule<T>(work: () => Promise<T>) {
    if (active < max) active++;
    else await new Promise<void>((resolve) => waiting.push(resolve));
    try {
      return await work();
    } finally {
      const next = waiting.shift();
      if (next) next();
      else active--;
    }
  };
}
