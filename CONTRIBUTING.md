# 参与贡献

感谢你愿意改进 x-agent。

## 行为准则

在 Issue、PR 与讨论中请保持尊重与建设性；骚扰、歧视或人身攻击不会被接受。详见 **[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)**。

## 如何贡献

1. **Issue**：先搜索是否已有相同问题；新建时请说明环境（OS、Python 版本）、复现步骤与期望行为。
2. **Pull Request**：尽量小而聚焦；关联已有 Issue 更佳。
3. **许可**：向本仓库提交代码即表示你同意在 **[LICENSE](LICENSE)**（MIT）条款下授权你的贡献；若你引入**第三方代码**，须确保其许可证与本项目兼容，并在 PR 中注明来源与许可证。

## 提交前自检

```bash
.venv/bin/python -m unittest discover -s tests -v
```

（Windows 请将 `.venv/bin/python` 换为 `.venv\Scripts\python.exe`。）
