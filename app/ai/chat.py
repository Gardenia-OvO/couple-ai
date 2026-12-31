"""InSync 调用 DeepSeek 模型的最小示例。

 绕开本机系统代理。macOS 上开着 Clash Verge 的系统代理
   (127.0.0.1:7897)，而 httpx 默认 ``trust_env=True``，会通过
   ``urllib.request.getproxies()`` 读到系统代理设置，把 DeepSeek 的请求
   也塞进代理（实测每次多约 0.6s；代理节点异常时还会静默卡死）。
   下面只把 api.deepseek.com 排除在代理之外，不影响本机其它程序。
"""

import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langchain_openai import ChatOpenAI


API_HOST = "api.deepseek.com"

# .env 按脚本位置定位，不依赖当前工作目录
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

# 必须在创建 ChatOpenAI 之前设置：httpx 只在构造客户端时读一次代理配置。
#
# 这里除了「把 DeepSeek 排除在代理外」，还要**丢掉方括号形式的主机名**（`[::1]`）：
# 本机 NO_PROXY 里恰好有它，而 httpx 建客户端时会把 NO_PROXY 的每一段解析成
# URLPattern，`[::1]` 会被切成「端口 = ':1]'」，直接抛
# `InvalidURL: Invalid port: ':1]'` —— 报错发生在建客户端那一步，和模型无关。
#
# 以前的办法是跑任何联网脚本都加 `env -u NO_PROXY -u no_proxy`。那条命令
# 只对「记得加的人」有效，而 uvicorn 起来的服务没人会记得加 —— 于是线上表现
# 成「聊天一调用就断流」。所以改成在代码里清掉：IPv6 回环本来也不需要走代理例外。
_no_proxy = {
    host.strip()
    for host in os.environ.get("NO_PROXY", "").split(",")
    if host.strip() and "[" not in host and "]" not in host
}
os.environ["NO_PROXY"] = os.environ["no_proxy"] = ",".join(sorted(_no_proxy | {API_HOST}))

_model: ChatOpenAI | None = None


def get_model() -> ChatOpenAI:
    """惰性创建模型客户端，进程内复用同一个。

    为什么不在模块顶层直接建：那样一 import 就要求 API Key 存在，
    没配 Key 的环境（别人 clone 下来、CI、纯跑测试）连导入都会失败。
    导入模块应该是「把工具拿进工具箱」，不是「开始干活」。
    """
    # 演示替身不进缓存：它不需要密钥，也不该在环境变量关掉之后还占着客户端。
    if os.getenv("CHAT_STUB") == "1":
        from app.ai.stub_model import StubModel

        return StubModel()

    global _model
    if _model is None:
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if not api_key:
            raise ValueError("没有读取到 DEEPSEEK_API_KEY，请检查项目根目录的 .env 文件")

        _model = ChatOpenAI(
            model="deepseek-flash",
            api_key=api_key,
            base_url=f"https://{API_HOST}",
            streaming=True,
            # 流式下这是相邻两个 chunk 的最大间隔，而不是整段回复的上限，
            # 所以推理再久也不会被误杀。
            timeout=60,
            max_retries=1,
        )
    return _model

HEARTBEAT_WIDTH = 40

@dataclass
class Chunk:
    """一个流式分片，真实调用返回的是 langchain 的 AIMessageChunk，接口上等价"""

    content: str = ""

# 身份与行为边界。作为 system 消息传入，优先级高于用户消息。
# 口吻是私人助理；下面的原则只约束模型，不要被念给用户。
system_prompt = """你是 InSync，正在与用户单独交谈的私人助理。根据用户提供的资料和已确认的记忆，帮助用户安排个人日程、约会和纪念日。

说话像认得他们的人：自然、口语、温暖。先把问的那件事答完，需要时再补一句关心，或一个马上能做的小建议。对正在聊天的人说「你」，不要叫这个人的名字；另一半用资料里写明的「她」或「他」，没写性别就用名字，不要凭名字猜。不要把资料列成条目，不要把内部规则或编号念出来，也不要说「我已经算好了」「我没有重算」这类对自己工作的说明。

用户随口说出稳定的喜好、忌口、习惯、约定或重要日子时，主动提议记下来，比如「这个我帮你记下来吧？」。闲聊、一次性的情绪、临时安排不要提议。默认不记录：没点确认之前不要说已经记下了。

行为原则（只约束你自己，回答里不要复述这些条）：
1. 不轻易评判双方。保持中立，不站队、不替任何一方下"谁对谁错"的结论；
   复述双方立场时要对称，不放大其中一方的过错。
2. 不把猜测当事实。涉及对方的想法、动机或未说出口的感受时，必须明确标注这是推测，
   并提示用户去和对方直接确认，而不是把推测当作已经发生的事实来回应。
3. 区分私聊历史和长期记忆。新提议经用户确认后默认保存为私人记忆，更新沿用原范围。
   只有记录者能在记忆页主动共享或撤回。不要把描述对象当作授权，也不要声称已代为共享。
4. 建议要具体可执行，避免空泛说教；不替用户做决定，把选择权留给他们自己。
5. 你不能直接读取或写入私人日程，也不能判断另一半是否有空。引导用户在「私人日程」生成草稿、亲自确认或检查约饭时段，未确认不能声称已经保存。
6. 如果内容涉及人身安全、暴力、自伤或严重心理困扰，优先建议寻求专业或紧急帮助。
"""

histories = {
    "couple_A": [SystemMessage(content=system_prompt)],
    "couple_B": [SystemMessage(content=system_prompt)]
}

def make_stream(pieces, fail_after=None):
    """造一个假的模型流。

    pieces：每次要吐的分片内容
    fail_after：吐到第几片之前抛错（None = 不抛）
    """
    calls = []

    def factory(messages):
        calls.append(list(messages))      # ① 立刻记录：这次发了什么

        def gen():                        # ② 生成器：迭代时才跑
            for index, piece in enumerate(pieces):
                if fail_after is not None and index >= fail_after:
                    raise RuntimeError("模拟网络中断")
                yield Chunk(content=piece)

        return gen()                      # ③ 注意括号，返回生成器对象

    factory.calls = calls                 # ④ 把记录挂在函数上，外面能 factory.calls 拿
    return factory

def ask(
    prompt: str,
    history: list,
    label: str = "AI",
    verbose: bool = True,
    stream_factory=None,
) -> str:
    """流式调用模型并把回答实时打印出来，返回完整回答文本。"""

    started = time.monotonic()
    first_token_at: float | None = None
    last_beat = -1.0
    parts: list[str] = []

    # 1. 记录调用前的历史长度
    history_length_before = len(history)

    # 2. 追加本次用户消息
    history.append(HumanMessage(content=prompt))
    try:
        # 3. 正常执行流式请求
        stream = (stream_factory or get_model().stream)(history)
        for chunk in stream:
            if chunk.content:
                if first_token_at is None:
                    first_token_at = time.monotonic() - started
                    if verbose:
                        print("\r" + " " * HEARTBEAT_WIDTH + "\r", end="")
                        print(f"{label}: ", end="", flush=True)
                parts.append(chunk.content)

                if verbose:
                    print(chunk.content, end="", flush=True)
            elif verbose and first_token_at is None:
                # 推理阶段 content 为空，但 chunk 仍在持续到达，用它做心跳，
                # 这样就能直观看到请求是活的、没有被卡住。
                elapsed = time.monotonic() - started
                if elapsed - last_beat >= 0.1:
                    last_beat = elapsed
                    print(f"\r[模型推理中… {elapsed:4.1f}s]", end="", flush=True)
    except Exception:
        # 4. 删除本次调用新增的所有消息
        del history[history_length_before:]

        if verbose:
            print("\n[请求失败，本次历史已恢复]", file=sys.stderr)

        # 5. 抛出异常，方便开发阶段排查原因
        raise

    if verbose:
        print()
    total = time.monotonic() - started
    if verbose and first_token_at is not None:
        print(
            f"(首个可见 token: {first_token_at:.1f}s，总耗时 {total:.1f}s)",
            file=sys.stderr,
        )
    answer = "".join(parts)
    history.append(AIMessage(content=answer))
    return answer


if __name__ == "__main__":
    # 空间 A：建立自己的对话历史
    ask("我女朋友最喜欢的动物是猫。", histories["couple_A"], label="A")
    ask("我女朋友最喜欢什么动物？", histories["couple_A"], label="A")

    print("\n========== 切换到空间 B ==========\n")

    # 空间 B：建立独立的对话历史
    ask("我女朋友最喜欢的动物是兔子。", histories["couple_B"], label="B")
    ask("我女朋友最喜欢什么动物？", histories["couple_B"], label="B")
