"""密码哈希的临时验收脚本。

跑（注意是 -m，见文末说明）：

    .venv/bin/python -m scripts.check_password

这只是开发时的检查，不是正式测试。正式版最后会搬进 tests/test_auth.py。
"""

from app.security import hash_password, verify_password

# ① 格式：6 段、字段合法
h = hash_password("couple2026")
print("哈希串:", h)

parts = h.split("$")
assert len(parts) == 6, f"段数不对: {len(parts)} → {parts}"
assert parts[0] == "scrypt", f"算法名不对: {parts[0]}"
assert int(parts[1]) == 16384 and int(parts[2]) == 8 and int(parts[3]) == 1, (
    f"参数不对: n/r/p = {parts[1:4]}"
)
print("① 格式 ✓")

# ② 随机盐：同样密码两次结果不同
h2 = hash_password("couple2026")
assert h != h2, "两次结果一样 → salt 没随机"
print("② 随机盐 ✓")

# ③ 正确密码验得过、错误密码验不过
assert verify_password("couple2026", h) is True, "正确密码验不过"
assert verify_password("couple2027", h) is False, "错误密码验过了"
print("③ 对错判定 ✓")

# ④ 脏数据必须返回 False，而不是抛异常
dirty_cases = [
    "",                              # 空串
    "abc",                           # 段数不够
    "scrypt$1$8$1$bad$bad",          # base64 解不开
    "scrypt$abc$8$1$YWJj$YWJj",      # n 不是数字
    "scrypt$16384$…$…$YWJj$YWJj",    # 之前那个带省略号的脏数据
]
for bad in dirty_cases:
    result = verify_password("couple2026", bad)
    assert result is False, f"脏数据没返回 False: {bad!r} → {result!r}"
print("④ 脏数据不炸 ✓")

print("\n全部通过")

# ─────────────────────────────────────────────────────────────
# 为什么命令里是 `-m scripts.check_password` 而不是 `scripts/check_password.py`？
#
# 直接跑一个文件时，Python 把**那个文件所在的目录**（scripts/）放进 sys.path，
# 于是 `import app` 找不到项目根目录下的 app 包 → ModuleNotFoundError。
# 用 `-m` 时，Python 把**当前工作目录**放进 sys.path，从项目根运行就对上了。
# （这也正是 pytest.ini 里 pythonpath = . 要解决的是同一个问题。）
