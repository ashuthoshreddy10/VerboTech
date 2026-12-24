import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  test: { include: ["src/**/*.test.{js,jsx}"], environment: "jsdom", setupFiles: "./src/test/setup.js", restoreMocks: true },
  build: {
    rollupOptions: {
      output: {
        /**
         * Split the heavy third-party libraries out of the app chunk.
         *
         * Without this everything lands in one ~530 kB file that must be
         * re-downloaded whenever a single line of app code changes. Vendor
         * code changes far less often than app code, so separating it means a
         * deploy usually invalidates only the small app chunk.
         *
         * Firebase and Chart.js are the two worth isolating: Firebase is
         * needed on the login screen, Chart.js only on the history/trends
         * screens, so splitting them also stops chart code from blocking
         * first paint.
         */
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;

          // Match on the package directory name rather than a substring of the
          // whole path. A loose `includes("/react/")` test splits React's own
          // internals across two chunks (scheduler in one, react-dom in the
          // other), which rollup reports as a circular chunk dependency.
          const pkg = id.split("node_modules/").pop().split("/");
          const name = pkg[0].startsWith("@") ? `${pkg[0]}/${pkg[1]}` : pkg[0];

          // React and everything that shares its internals must stay together.
          if (/^(react|react-dom|scheduler|react-router|react-router-dom)$/.test(name)) {
            return "react";
          }
          if (name === "firebase" || name.startsWith("@firebase")) return "firebase";
          if (name === "chart.js" || name === "react-chartjs-2") return "charts";
          if (name.startsWith("@mediapipe")) return "mediapipe";
          if (name === "framer-motion" || name === "motion-dom" || name === "motion-utils") {
            return "motion";
          }
          return "vendor";
        },
      },
    },
  },
});
