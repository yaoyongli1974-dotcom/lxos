# 构建总览

## 1. 规划中的构建流程

```text
Debian Stable 13 基础
  → 包集合与桌面定制（XFCE）
  → 自研应用与系统服务 DEB 包
  → Debian Live Build 配置
  → ISO 生成
  → 校验与启动/安装测试
```

详细可重复性要求见 `docs/build/REPRODUCIBLE_BUILD.md`；ISO 候选技术见 ADR-0006。

## 2. 当前阶段

本轮仅建立 Python 工程构建：`make build` 生成 wheel 与 sdist，`make package-check` 验证元数据。
这不是系统构建，也不是 ISO 构建。

## 3. 目录约定

- `build/`：预留给 Live Build 配置与输出（当前只有说明文件）；
- `dist/`：Python 包构建产物，已被 `.gitignore` 忽略；
- `packaging/`：DEB 打包源码（当前为空）。

## 4. 纪律

不提交 ISO、镜像、DEB 二进制或临时构建产物；不安装或修改宿主系统构建环境。
