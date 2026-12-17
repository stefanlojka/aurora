import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { Root } from "./Root";

createRoot(document.getElementById("root")!).render(<Root Router={BrowserRouter} />);
