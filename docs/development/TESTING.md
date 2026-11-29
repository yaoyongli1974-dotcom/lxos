# 测试体系

## 1. 目录结构

```text
tests/
├── unit/
│   ├── test_project_info.py
│   ├── test_project_check.py
│   ├── test_doc_check.py
│   └── test_package_check.py
└── integration/
    └── README.md
```

`tests/integration/` 当前只有说明文件，本轮无集成测试。

## 2. 运行方式

```sh
make test
python -m pytest tests/unit -v
```

首次运行前需 `make install-dev` 安装开发依赖与可编辑包。

## 3. 测试要求

- 使用 pytest；可重复执行，结果稳定；
- 不依赖网络、宿主系统修改、root 权限、特定用户目录或开发者私有文件；
- 结果可直接用于 CI；
- 项目信息与版本相关测试覆盖：名称、版本获取、版本格式、阶段、字段完整性、未知版本值、接口可导入、包可安装；
- 自检工具测试覆盖：正常项目、VERSION 缺失、VERSION 格式错误、README 缺失、关键配置缺失、JSON 输出、不修改文件；
- 使用 `tmp_path` fixture 构造临时仓库，不触碰真实仓库；自检子进程设置 `PYTHONDONTWRITEBYTECODE=1`，避免产生 `__pycache__`。

## 4. 覆盖率原则

本轮只对基础模块建立合理覆盖。禁止为追求覆盖率数字而：

- 测试无意义常量；
- 创建大量重复测试；
- 删除未通过测试或无理由跳过测试；
- 修改测试使其失去实际验证意义。

## 5. 当前状态

本轮单元测试均已实现并通过本地验证；集成测试尚未实现（无系统组件可集成）。
