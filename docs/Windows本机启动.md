# Windows 本机启动

> 目标：**双击一下就能跑**；跑不起来时，知道该看哪一行、该跳过哪一步。
>
> 这份文档只管「在开发机上把它跑起来」。生产部署见 [部署说明](部署说明.md)。

---

## 一、首次运行

在项目根目录用 PowerShell 运行 install-requirements.ps1，然后在 mobile 目录执行 pnpm install --frozen-lockfile。按 .env.example 在本机配置 .env。旧数据库先备份，再按部署说明执行对应迁移。

## 二、日常启停

双击 start-all.bat 后，服务在后台运行。脚本会检查后端健康状态、前端首页和 Vue 组件，再打开 http://127.0.0.1:5173。错误日志在 .tools/backend.err 和 .tools/frontend.err。

双击 stop-all.bat 停止当前项目的服务。端口归属无法核实时脚本会报错并保留进程。

默认只接受本机访问。需要手机访问时，先停止服务，再在可信网络中执行 .\start-all.bat -Lan。手机打开 http://电脑局域网地址:5173，后端依然只监听本机。

## 三、装依赖：唯一会联网的一步

```powershell
powershell -ExecutionPolicy Bypass -File D:\couple-ai\install-requirements.ps1
```

脚本做三件事，顺序是有原因的：

1. **先本地对版本**（`scripts/check_requirements.py`，不联网）。全对齐就直接退出——
   这一步是为了避免「明明啥都不缺，pip 又去问一遍索引，看起来像卡住了」。
2. **真缺才下载**：先清华源、再阿里源，超时 120 秒、重试 10 次（pip 默认 15 秒 × 5，
   在家庭宽带 + 代理下不够下一个 90MB 的 wheel）。
3. **解包目录换成项目内的 `.tmp\pip`**（`TMPDIR`）。系统临时目录不可写时，
   症状是「下载 100% 之后 WinError 5」，看着像网络问题，其实不是。

想手动来一遍：

```powershell
D:\couple-ai\.venv\Scripts\python.exe -m pip install -r D:\couple-ai\requirements.txt `
  --index-url https://pypi.tuna.tsinghua.edu.cn/simple --timeout 120 --retries 10
```

### 下载失败的四种样子，对应四种原因

| 报错 | 真正的原因 | 怎么办 |
| :--- | :--- | :--- |
| `SSL: DECRYPTION_FAILED_OR_BAD_RECORD_MAC` / `EOF occurred in violation of protocol` | 代理或中间设备在截 TLS 流 | 关掉代理；或给 pip 加 `--proxy http://127.0.0.1:7897` 走代理 |
| `Read timed out` | 单包太大、超时太短 | `--timeout 120 --retries 10`（脚本已带） |
| 清华源也超时 | 这条线路对 `files.pythonhosted.org` 的 CDN 断流，换镜像治标 | 换阿里源；或者一次性 `pip download` 到本地再 `--no-index` 装 |
| `WinError 5` / `Permission denied`（下载已经 100%） | 不是网络，是**解包目录**写不进去 | 设 `TMPDIR` 到项目内（脚本已做） |
| `No matching distribution found` | 版本号在 PyPI 上不存在（比如当年 pymysql 写 2.2.8） | 去掉 `==` 看索引上的真实版本，别硬猜 |

### 3.2 前端依赖与测试

在 mobile 下运行 pnpm install --frozen-lockfile，使用仓库里的 pnpm-lock.yaml。用 pnpm test 和 pnpm build 检查前端。

在项目根目录执行 powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\test-windows.ps1。脚本为当前进程设置可写的 TEMP 和 TMP，避免 Chroma 新建测试索引时报 SQLite code 14。

## 四、这台机器上的三个环境坑（脚本为什么长那样）

这三条都会把「网络/配置问题」伪装成「代码坏了」，所以写死在启动脚本里：

1. **`NO_PROXY` 里有 `[::1]`** → httpx 建客户端时抛
   `InvalidURL: Invalid port: ':1]'`，请求一个字节都发不出去。系统层面赋值不生效，
   只能在进程内改，所以 `run_backend.py` 在所有 import 之前重写它。
2. **`huggingface.co` 直连 TLS 断流** → 模型必须走 `HF_ENDPOINT=https://hf-mirror.com`
   （`.env` 里已配，`run_backend.py` 里还有 setdefault 兜底）。
3. **默认缓存目录写不进去**（`os error 5`）→ HF / fastembed 缓存都改到
   `data\` 下，临时文件改到 `.tmp\` 下。

推论：**别用裸 `uvicorn app.main:app` 起后端**，那三个修正一个都不会生效；
同理，写脚本调 API 时如果 httpx 报 `Invalid port: ':1]'`，先把 `NO_PROXY` 里的
`[::1]` 去掉（或直接在进程内重设）。

---

## 五、换 DeepSeek key

`.env` 第 1 行：

```ini
DEEPSEEK_API_KEY=sk-...
```

改完**必须重启后端**（`.env` 只在启动时读一次）。验证不用看聊天窗口：

```powershell
curl.exe -s -H "Authorization: Bearer <你的 key>" https://api.deepseek.com/user/balance
```

返回里有 `is_available: true` 就是能用；401 是 key 错，402 是余额不足。
（`curl.exe` 而不是 `curl`：PowerShell 里 `curl` 是 `Invoke-WebRequest` 的别名。）

---

## 六、出问题先看这三行

```powershell
curl.exe -s http://127.0.0.1:8000/health                          # 后端活着吗
.venv\Scripts\python.exe scripts\check_requirements.py            # 依赖齐吗
curl.exe -s -o NUL -w "%{http_code}" http://127.0.0.1:5173        # 前端活着吗
```

三个都正常还报错，再跑 `scripts\smoke_mobile_api.py`——它把「两个人从注册到聊天
到记忆到退出」整条路走一遍，比看界面更快定位是哪一层坏了。
