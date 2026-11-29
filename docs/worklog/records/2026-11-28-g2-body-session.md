# G2 身体会话配对

- 日期与作者：2026-11-28 · Codex
- 机器与环境：`g2-dc` · Linux · 工作区 Python 3.10.12
- 分支与基线：`feat/g2-body-session @ c09fd66`，改动在工作树
- 类型：实现及离线验证

迁入 ADB 设备选择、生命周期和 logcat 回调。通过可编辑安装提供原始位姿，G2 换轴留在 Wholebody。

ADB Fake 回归 13 项通过。 真机未运行。 [Wholebody 实施记录](../../../../wholebody/docs/worklog/records/2026-11-28-g2-body-session.md)

## 独立设备诊断

2026-11-29 · Codex · `g2-dc` · `feat/g2-body-session @ c09fd66` 工作树。`python -m oculus_reader` 输出设备变换、按键和接收年龄，退出关闭 logcat。解析失败的行不调用样本回调。工作区 Python 3.10 的 13 项 ADB 测试和 Fake CLI 通过，真机未运行。
