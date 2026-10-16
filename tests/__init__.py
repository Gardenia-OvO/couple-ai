"""测试包。

加上这个 ``__init__.py``，测试模块才能用 ``from tests.helpers import ...``
这样的绝对导入（配合 pytest.ini 里的 ``pythonpath = .``），
不必依赖 pytest 的 rootdir 插入顺序。
"""
