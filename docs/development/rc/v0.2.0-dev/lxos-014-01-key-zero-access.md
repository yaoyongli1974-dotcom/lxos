# LXOS-014 发布密钥零访问与 API 最小权限

## 密钥引用审计

真实 grep 覆盖 `LXOS_ATTESTATION_VERIFY_KEY` 的全部引用：

* `.github/workflows/iso-build.yml`：环境验证注释、path-probe、Release Gate、带密钥的 secret scan。
* `tools/environment_protection_verify.py`：常量、步骤顺序检查、workflow 隔离检查。
* `tests/build/test_ci_workflow.py` 与 `tests/unit/test_environment_protection_verify.py`：密钥隔离、顺序、失败路径测试。

## 整改

* `path-probe`、`release-gate`、带密钥的 `release-secret-scan` 现在全部要求
  `success() && steps.env-protection.outcome == 'success'`。
* 环境验证失败时，增加 `release-secret-scan-no-key` 失败路径：
  `if: failure() && steps.env-protection.outcome != 'success'`，不注入任何验证密钥，
  不使用 `--secret-env`，写入中性报告 `upload-scan-release-no-key.json`。
* 密钥仍只在 `$RUNNER_TEMP` 临时文件中出现，使用 `umask`、`trap`、`chmod 600`；
  不通过 job outputs、artifact、cache、命令行参数或报告传播。
* Release Gate 报告上传接受两条扫描路径之一；最终 ISO 上传仍要求带密钥扫描成功且所有门禁成功。
* 新增 6 个 workflow 测试：没有 `always()` 步骤注入验证密钥、所有密钥步骤要求环境验证成功、
  失败路径无密钥、上传条件覆盖两种扫描但最终上传仍要求密钥扫描成功。

结论：ZERO_ACCESS_CODE_ACCEPTANCE **PASS**（代码与自动化层面）。

