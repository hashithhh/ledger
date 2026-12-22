import { useEffect, useState, type ReactNode } from "react";

export function Failure({ message, retry }: { message: string; retry: () => void }) {
  return <p role="alert" className="error">{message} <button onClick={retry}>Try again</button></p>;
}

// Key this boundary by resource so a late response cannot replace a newer selection.
export function Load<T>({ read, name, children }: {
  read: () => Promise<T>;
  name: string;
  children: (data: T) => ReactNode;
}) {
  const [attempt, retry] = useState(0);
  return <Request key={attempt} read={read} name={name} retry={() => retry(n => n + 1)}>
    {children}
  </Request>;
}

function Request<T>({ read, name, children, retry }: {
  read: () => Promise<T>;
  name: string;
  children: (data: T) => ReactNode;
  retry: () => void;
}) {
  const [request] = useState(() => read);
  const [result, setResult] = useState<{ data: T } | { error: string }>();
  useEffect(() => {
    let current = true;
    request().then(
      data => current && setResult({ data }),
      error => current && setResult({ error: error.message }),
    );
    return () => { current = false; };
  }, [request]);
  if (!result) return <p role="status">Loading {name}…</p>;
  if ("error" in result) return <Failure message={`Could not load ${name}. ${result.error}`}
    retry={retry} />;
  return children(result.data);
}
