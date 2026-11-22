// SSE（Server-Sent Events）解析器
//
// 为什么不用 `EventSource`：它只支持 GET，而我们的 `/chat/stream` 是 POST
// （要带 JSON 正文和 Authorization 头）。所以只能自己从 `fetch` 的字节流里切帧。
//
// SSE 的协议很简单，就三条：
//   1. 一个空行（`\n\n`）分隔一帧；
//   2. `data: xxx` 是正文，一帧可以有多行 data，按换行拼起来；
//   3. 以 `:` 开头的是注释（我们的心跳 `: ping` 就是这种），客户端应忽略。
//
// 难点不在协议，在**分片**：网络给的字节块和帧边界没有任何关系，
// 一帧可能被切成两半，也可能两块里正好有几帧。所以必须自己维护缓冲区。

/** 把一帧原始文本解析成一个事件；认不出来就返回 null。 */
function parseFrame(raw) {
  const lines = raw.split("\n");
  const dataLines = [];
  let isCommentOnly = true;

  for (const line of lines) {
    if (line.startsWith(":")) continue;              // 注释：心跳
    if (line.trim() === "") continue;
    if (line.startsWith("data:")) {
      isCommentOnly = false;
      dataLines.push(line.slice(5).replace(/^ /, ""));
    }
  }

  if (isCommentOnly) return { type: "ping" };
  if (dataLines.length === 0) return null;

  try {
    return { type: "data", payload: JSON.parse(dataLines.join("\n")) };
  } catch {
    return { type: "broken", raw };
  }
}

/**
 * 造一个有状态的解析器：喂它字节块，它吐出这一块里能凑齐的事件。
 *
 *   const push = createSSEParser();
 *   for (const event of push(textChunk)) { ... }
 */
export function createSSEParser() {
  let buffer = "";

  return function push(text) {
    // 有些代理会把换行改成 \r\n，先统一，否则永远切不出帧
    buffer += text.replace(/\r\n/g, "\n");

    const events = [];
    let boundary;
    while ((boundary = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = parseFrame(raw);
      if (event) events.push(event);
    }
    return events;
  };
}
