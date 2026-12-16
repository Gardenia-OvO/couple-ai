# CoupleAI 开发交接

## 接手任务

- 先读根目录 PROJECT_STATUS.md，再核对当前分支、最近提交和未提交改动。用户指定的任务优先。
- 本地运行 `git status -sb` 和 `git log -3 --oneline`。联网时核对 origin 指向本仓库后执行 `git fetch origin dev`，用 `git show origin/dev:PROJECT_STATUS.md` 查看远端交接。仅使用 GitHub 时显式指定 dev。离线时注明依据的版本。
- 若当前分支与 dev 不同，先比较差异。保留本地工作，不自动切换分支、覆盖文件或强推。日志与代码不一致时按实际代码和测试结果修正。

## 结束开发

- 进度有变化时主动更新 PROJECT_STATUS.md，写明日期、分支、已完成内容、验证范围、阻塞和下一步。详细工作日志直接同步到 OneNote「CoupleAI → 开发日志」，按已有 Day 编号续写，同日更新已有页面，不在仓库生成日志。若同步失败，明确报告。项目企划书不入库，APK 留档沿用 docs/android-build-history.md。纯问答无需改文件。
- 提交前检查差异，保留其他设备新增的交接内容。只在授权范围内提交和推送。明确告知哪些改动仅在本地，哪些已推送到哪个分支。
- 公开文档中不得写入聊天原文、个人信息、真实位置、密钥、令牌或本机配置。
