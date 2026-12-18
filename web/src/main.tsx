import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import "./tailwind.css";
import "./styles.css";
import "./themes.css";
import "./studio.css";

const container = document.getElementById("root");
if (!container) throw new Error("Root container was not found.");

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
