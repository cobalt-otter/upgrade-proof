# UpgradeProof

用旧版本生成的文件，新版本能打开吗？导入后，数据的含义是否一致？如果需要回滚，能否逐字节恢复旧文件？UpgradeProof 用一份本地配方完成这些检查，并生成独立 HTML 报告和 JSON 证据。运行需要 Python 3.9 或更高版本，无运行时依赖，可完全离线使用。

[English quickstart](README.md) · [失败报告示例](docs/demo-breaking/report.html) · [对应的 JSON](docs/demo-breaking/report.json)

## 五分钟上手

解压源码，在项目根目录运行以下命令。Windows 上可将 `python3` 换成 `py -3`。每次请选择新的输出目录名。

```sh
python3 -m upgradeproof plan fixtures/ledger-happy.json
python3 -m upgradeproof run fixtures/ledger-happy.json --out happy-results
python3 -m upgradeproof run fixtures/ledger-breaking.json --out breaking-results
```

打开 `happy-results/report.html`。旧版 PocketLedger 写出测试账本，兼容的新版本完成迁移，报告逐户列出迁移前后的余额：alpha 为 950 分，beta 为 300 分，合计 1,250 分。回滚后的 SHA-256 与迁移前相同。

再打开 `breaking-results/report.html`。这次候选版本只接受 `ledger/2`，收到旧格式 `ledger/1` 时返回错误。命令按设计退出 1。报告可以复制失败步骤，同时显示跳过的断言和已经验证的回滚结果。

```sh
python3 -m upgradeproof report breaking-results/report.json --out failure.html
python3 -m upgradeproof run fixtures/ledger-happy.json --dry-run
```

`plan` 和 `--dry-run` 只校验配方及内容哈希。`report` 可以从已保存的 JSON 重新生成网页。旧报告如果缺少候选文件的校验证据，网页会标记为 **Review required**（需要复核）。重新运行原配方即可采集证据。

## 离线安装

```sh
python3 tools/build_zipapp.py upgradeproof.pyz
python3 upgradeproof.pyz --version
python3 upgradeproof.pyz examples demo-inputs
python3 upgradeproof.pyz run demo-inputs/surveydelta-archive.json --out survey-results
```

生成的 `upgradeproof.pyz` 可复制到另一台装有兼容 Python 的电脑。工具、示例数据和许可证均已打包。也可在虚拟环境中运行 `python3 -m pip install .`，然后直接使用 `upgradeproof` 命令。若需离线构建 wheel，请参阅英文安装说明。

## 示例与判定

| 配方 | 验证内容 |
| --- | --- |
| `ledger-happy.json` | 执行两个经过哈希白名单校验的合成程序，检查实际子进程迁移、数据语义和回滚 |
| `ledger-breaking.json` | 复现候选程序拒绝旧格式的行为，保留准确的失败步骤和回滚证据 |
| `submitcheck-archive.json` | 从 SubmitCheck v0.1 公开合成 ZIP 的只读副本导入三个条目的元数据 |
| `surveydelta-archive.json` | 从 SurveyDelta v0.1 公开合成 XLSX 的只读副本导入三个问题，区分选项代码 `01` 和 `1` |

后两项只验证 UpgradeProof 适配器对历史样本的向后兼容性。上游应用自身的升级行为需要单独运行验证。

退出码 0 表示成功，1 表示兼容性或语义回归，2 表示配置、哈希、资源限制、超时、I/O 或回滚错误，3 表示遇到暂不支持的功能。开始暂存后，失败或不支持的判定也会生成报告。输入必须是合成数据。工具在独立临时目录内操作，结束时重新校验原始文件哈希。

[配方与报告字段](docs/SCHEMA.md) · [适配器与样本来源](docs/FORMATS.md) · [验证记录](docs/VERIFICATION.md) · [MIT 许可证](LICENSE) · [第三方声明](THIRD-PARTY-NOTICES)
