const names: Record<string, string> = {
  task_completion: "Task completion",
  groundedness: "Groundedness",
  tool_call_correctness: "Tool calls",
  path_efficiency: "Path length",
};

export function Scorer({ id, version }: { id: string; version?: string }) {
  return <span title={id}>{Object.hasOwn(names, id) ? names[id] : id}
    {version && <small title={version}> {version.length > 26 ? version.slice(0, 23) + "…" : version}</small>}
  </span>;
}
