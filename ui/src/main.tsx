import { createRoot } from "react-dom/client";

import { App } from "./App";
import "./index.css";

const box = document.getElementById("root");
if (box) createRoot(box).render(<App />);
