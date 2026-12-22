import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles.css";

const demo = import.meta.env.MODE === "demo" ? (await import("./demo")).recordedApi() : undefined;
if (demo && !location.hash) history.replaceState(null, "", "#/runs");
const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <App demo={demo} />
    </StrictMode>,
  );
}
