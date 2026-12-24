import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The website as written, except that signing in is replaced by a stand-in.
export default defineConfig({
  root: fileURLToPath(new URL("..", import.meta.url)),
  cacheDir: "node_modules/.vite-e2e",
  plugins: [react()],
  define: { "import.meta.env.VITE_BACKEND_URL": JSON.stringify("http://127.0.0.1:5299") },
  resolve: {
    alias: {
      "firebase/auth": fileURLToPath(new URL("./auth-stub.js", import.meta.url)),
      "firebase/app": fileURLToPath(new URL("./auth-stub.js", import.meta.url)),
    },
  },
  server: { host: "127.0.0.1", port: 5299, strictPort: true },
  optimizeDeps: {
    include: ["react", "react-dom/client", "react-router-dom", "framer-motion", "lucide-react", "chart.js", "react-chartjs-2", "@mediapipe/tasks-vision"],
  },
});
