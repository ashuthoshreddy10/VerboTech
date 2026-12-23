import { Component } from "react";
import { reportError } from "../utils/reportError";

/** One broken screen should not leave the user looking at a blank page. */
export default class ErrorBoundary extends Component {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error, info) {
    console.error("Screen crashed:", error, info.componentStack);
    reportError(error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="center-screen">
        <div>
          <h1 style={{ fontSize: "1.6rem", marginBottom: 10 }}>This page stopped working</h1>
          <p style={{ marginBottom: 20 }}>Your scored sessions are safe. Reload to carry on.</p>
          <a className="btn btn-primary" href="/app">Reload</a>
        </div>
      </main>
    );
  }
}
