import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// SCILINK_API_PORT (env or webui/.env.local) retargets the dev proxy, so a
// dev build can run beside an already-running `scilink ui` on 8422.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "SCILINK_");
  const apiPort = process.env.SCILINK_API_PORT || env.SCILINK_API_PORT || "8422";
  return {
    plugins: [react()],
    server: {
      proxy: {
        "/api": {
          target: `http://127.0.0.1:${apiPort}`,
          changeOrigin: true,
        },
      },
    },
  };
});
