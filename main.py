"""本地启动入口。

    .venv/bin/python main.py

等价于 ``.venv/bin/uvicorn app.main:app --reload``，
启动后打开 http://127.0.0.1:8000/docs 可以直接在 Swagger 页面上试用接口。

（这个文件原来是 PyCharm 生成的一行示例代码，第二天做服务化时换成了真正的启动入口。）
"""

from __future__ import annotations

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
