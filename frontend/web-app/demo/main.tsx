import "./storage";
import "./install";
import { createRoot } from "react-dom/client";
import { HashRouter } from "react-router";
import { Root } from "../src/Root";
import { DemoBar } from "./DemoBar";

// The address after the #: the host knows one page only.
const element = document.getElementById("root")!;
Object.assign(element.style, { display: "flex", flexDirection: "column", minHeight: "100vh" });
createRoot(element).render(<Root Router={HashRouter}><DemoBar /></Root>);
