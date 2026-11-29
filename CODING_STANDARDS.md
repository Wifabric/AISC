# AISC 编码标准（评审期读）

> 本文件由评审 agent（`/code-review` 的 Standards + Spec 轴）读取，不进实施 agent 的常驻上下文。判断级规则放这里；机械规则下沉到脚本/hook 或 `AGENTS.md` 门禁。

## 验收形态逐字实现

- 实施必须**逐字兑现** ticket 的 `验收形态`（`test` / `observation` / `handtest`）。
- 发现相邻代码做了不同的事，是「需要对齐」的信号，不是「照抄」的依据——先回 ticket 与 SPEC 确认语义，再决定是改代码还是提 D-N 改范围。

## ticket 的 root-cause 假设未经证实

- ticket 里的「根因 / 疑点」是**未证实的猜想**，不是事实。
- 实施前先对真实复现（真机报错）或 primary source（上游 API / 仓库结构）验证假设；假设错了，**先改工单再实施**，不照错误假设硬做。
