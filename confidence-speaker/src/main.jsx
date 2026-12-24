import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import "@fontsource-variable/inter";
import App from "./App";
import ErrorBoundary from "./components/ErrorBoundary";
import { watchForErrors } from "./utils/reportError";
import { watchTheme } from "./utils/theme";
import "./styles/main.css";
import "./styles/app.css";

watchForErrors();
watchTheme();

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ErrorBoundary>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </ErrorBoundary>
  </React.StrictMode>
);
