import React from "react";
import ReactDOM from "react-dom/client";
import "./styles.css";

const root = ReactDOM.createRoot(document.getElementById("root")!);
// The private build never imports the Firebase/cloud workspace.
const entry = import.meta.env.VITE_PUBLIC_DEMO === "true"
  ? import("./PublicDemo")
  : import.meta.env.VITE_LOCAL_ASR === "true"
    ? import("./LocalTranscription")
    : import("./App");
void entry.then(({ default: App }) => root.render(<React.StrictMode><App /></React.StrictMode>));
