# 如何维护 1.0.6 知识

[项目主页](../README.md) · [维护台操作](../web/README.md) · [测试指南](testing.md)

## 修订单条知识

1. 从最新的 `cangjie-1.0.6` 检出工作分支，确认工作区干净。多人并行时优先约定由一人合入数据库变更，其他人提交测试和修订建议。Git 无法按行合并两份 SQLite。
2. 运行 `python web/server.py`。按 ID 搜索，核对正文、官方出处、父级成员表以及相关测试。标题和摘要应分别回答“它是什么”和“怎样正确使用它”。正文只补充参数、返回值、异常、边界和示例。
3. 编写修改原因，预览差异，确认保存。页面保护声明块，避免普通文案编辑改变官方签名。涉及索引页中重复展示的说明时，也需核对上级目录。更改声明时应同步修改提取、勘误、声明摘要及验证用例。
4. 运行 `python verify.py`。受影响的示例和规则会因指纹变化而被拦截，按[规则测试说明](../tests/contracts/README.md)审阅后再更新锁文件，并运行相关 SDK 测试。没有关联测试的规则应补充能区分正确用法与常见错法的最小正例或反例。
5. 关闭维护台，检查数据库历史、变更说明和测试结果后提交。将 Skill 复制到其他项目时需同步整个目录。若独立副本存在本地修订，请先做备份和人工合并。

### 备份及检查差异

以下示例适用于 Bash。用 SQLite 的备份接口可以在应用打开时获得一致的副本。备份位于 Git 忽略的 `build/` 目录，命令拒绝复用已有的备份文件。

```sh
mkdir -p build
python - <<'PY'
from contextlib import closing
from pathlib import Path
import sqlite3
source = Path('.agents/skills/cangjie-coding/references/knowledge.sqlite3')
destination = Path('build/review.sqlite3')
destination.touch(exist_ok=False)
with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro', uri=True)) as db:
    with closing(sqlite3.connect(destination)) as backup:
        db.backup(backup)
PY
python web/server.py --db build/review.sqlite3 --port 0
```

回看单条修订时可在维护台打开“历史”，或在 SQLite 客户端中查询最近的变更。历史包含旧版正文与修改原因，提交前检查其中的敏感信息。

```sql
SELECT h.changed_at, h.doc_id, h.revision AS old_revision, d.revision AS current_revision, h.reason
FROM history AS h JOIN documents AS d ON d.id = h.doc_id
ORDER BY h.changed_at DESC LIMIT 30;
```

## 修改代码和发布包

- 主入口 [SKILL](../SKILL) 和 [scripts](../scripts) 是运行时代码的开发源。运行 `python build.py` 将必要文件同步到 `.agents/skills/cangjie-coding`。同步时保留已经编辑的数据库。
- `python build.py --check` 只读检查数据库和发布目录。分词变动后用 `python build.py --reindex` 从库内正文重建 FTS5，随后复测检索。
- 实验性的 C++ 检索器使用派生索引。修改知识后运行 `python scripts/maintenance/build_router.py` 并重新评测。不要将二进制程序、索引、SDK 或本地缓存纳入提交。

## 复现初始导入

这是核对初始版本和升级脚本的专用流程。它读入固定提交的历史 SQLite 及 [480 份原始资料的哈希清单](../scripts/maintenance/sources106.json)，只允许写入新文件。日常编辑的修订不会出现在新生成的初始库中。

```sh
mkdir -p build
python -m pip install beautifulsoup4==4.15.0 lxml==6.1.1
git show fcbfba295bd49b7f3643d94d5c7b841f3411f05c:.agents/skills/cangjie-coding/references/knowledge.sqlite3 > build/base-v2.sqlite3
python scripts/maintenance/import106.py build/base-v2.sqlite3 build/originals build/initial.sqlite3 --download
python scripts/validation/validate_structure.py --db build/initial.sqlite3
```

浅克隆如果没有历史提交，先获取该分支完整历史。已有原始资料缓存时，省略 `--download` 可完全离线导入。请求被拒、页面内容变化、签名漂移、异常名缺失或来源数不符时会中止。需核查上游变更并复核差异，不要直接跳过哈希检查。字节级复现还依赖 SQLite 版本和建库过程，本次环境使用 SQLite 3.55.0。

[导入器](../scripts/maintenance/import106.py) 保留已有的逻辑 ID、实践经验和测试附件，用 [API 提取器](../scripts/maintenance/api106.py) 重新解析签名和来源，再用[指南提取器](../scripts/maintenance/guide106.py)补充规则和工具链行为。[勘误流程](../scripts/maintenance/errata106.py) 校正经过复现的差异，隔离当前环境无法解析的声明。更新版本时应对新旧数据做独立比较，逐项复核本地历史后再合入活动库。
