import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  server: {
    // host: "0.0.0.0" 是手机能访问的前提：默认只监听 127.0.0.1，
    // 那样手机连上来只会「连接被拒绝」。
    host: "0.0.0.0",
    port: 5173,
    strictPort: true, // 端口被占用就直接报错，别悄悄换一个（那样手机上要改地址）
  },
});
