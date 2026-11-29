# LXOS-005 ISO 可复现构建报告

## 1. 结论

| 项目 | 状态 |
|---|---|
| 可复现性检查工具 | PASS（代码与单元测试） |
| 两次独立真实构建对比 | **NOT VERIFIED** |

按任务规则，缺少两次独立构建时不得给出 BYTE/FUNCTIONALLY_REPRODUCIBLE 结论。

## 2. 已实现

- 新增可执行 `tools/reproducibility_check.py`，比较两份真实 ISO、`build-info.json` 与 `package-manifest.json`。
- 判定维度：`two_independent_builds`、`byte_identity`、`build_parameters`、`package_set_and_versions`、`iso_boot_structure`。
- 结论取值：`BYTE_REPRODUCIBLE` / `FUNCTIONALLY_REPRODUCIBLE` / `NOT_REPRODUCIBLE` / `NOT_VERIFIED`。
- CLI：`--iso-a/b --build-info-a/b --manifest-a/b --output`；退出码 0 为可复现，1 为不可复现/未验证，4 为参数错误。
- Makefile 增加 `repro-check` 目标；`make check` 保持 Python-only。
- `tools/build_info.py` 尊重 `SOURCE_DATE_EPOCH`；未设置时使用真实 UTC，不伪造可复现时间戳。

## 3. 单元测试

`tests/unit/test_reproducibility_check.py`：

- byte reproducible
- not reproducible
- 缺少第二份构建 → NOT_VERIFIED
- CLI verdict

4 项全部通过。

## 4. 未验证项与升级条件

当前只有一份 canonical ISO。要升级为真实结论，需要：

1. 在相同源码 commit、相同依赖版本下执行第二次独立 `make iso-build`；
2. 保留第二份 ISO/build-info/manifest 与 SHA256；
3. 运行 `make repro-check` 并保存报告；
4. 若字节不一致但包集、版本、架构、El Torito 结构一致，可判定 FUNCTIONALLY_REPRODUCIBLE，否则 NOT_REPRODUCIBLE。

@1000@