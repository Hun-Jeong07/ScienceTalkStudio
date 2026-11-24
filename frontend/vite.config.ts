import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    // 개인 .env.local의 실제 Firebase 세션을 단위 테스트에서 사용하지 않는다.
    env: { VITE_AUTH_MODE: "mock", VITE_API_BASE_URL: "" },
  },
});
