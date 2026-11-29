import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  // host: true listens on the Wi-Fi network too, so a phone on the
  // same network can open the app at http://<laptop-ip>:5173
  server: { port: 5173, host: true },
  preview: { port: 5173, host: true }
});
