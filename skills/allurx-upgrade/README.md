# 跨仓库版本检查与升级

统一检查使用 [allurx-build](https://github.com/allurx/allurx-build) 的工程，找出版本差异、待处理的 PR 和容易遗漏的更新。无需手工维护项目版本表。

## 使用

```text
$allurx-upgrade
```

默认只读检查 `allurx` 名下可访问的接入工程，在对话中汇总结果。默认覆盖运行时、构建和测试工具、工作流、框架与锁定依赖，分列实际版本、共享基线、官方 LTS 或稳定目标及暂缓原因。可以限定范围，也可以明确要求实施。

```text
使用 $allurx-upgrade 将适用工程的 Node.js 开发环境统一到最新的 Active LTS，保留现有运行兼容范围，完成本地验证，先不提交。
```

匿名扫描仅覆盖公开仓库。Agent 会按已有访问权限和本地仓库补查，并标明无法核实的部分。提交、推送、合并、发布和部署按授权分别处理。

## 安装

按[仓库安装说明](https://github.com/allurx/agent-skills#安装)安装完整的 `skills/allurx-upgrade/`，无需构建。版本检查工具由 allurx-build 维护，运行条件见[依赖更新指南](https://github.com/allurx/allurx-build/blob/main/docs/dependency-updates.md)。

## 许可证

本 Skill 采用 [Apache-2.0 许可证](LICENSE.txt)。
