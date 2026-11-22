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

    // 把 /api 转发给后端。这样**前端和接口同源**：
    //   · 浏览器不再跨源，CORS 用不上（虽然后端还留着，给直连场景用）
    //   · 只要把 5173 这一个端口暴露出去（比如 Cloudflare 隧道），
    //     接口就跟着能用，不用再单独暴露 8000
    // 流式响应靠 http-proxy 原样透传，不会攒包。
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
