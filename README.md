# 格间 · 定格动画补帧素材在线精排

虚构的绒山纸偶动画组有两个机位、四位摄像和一名剪辑。灯位记录、自备亮卡测量和备份帧分散保存，曾把另一条灯位的补帧带进后期。格间关联镜头、实际帧、光照校准和排序政策，再给剪辑台出带版本的候选包。

查询围绕停格拍摄的失格镜头与替帧素材，交付可供剪辑导入且附校准依赖的镜头候选包。候选画面只有在原机位、近时距和当前校准适用时参与排名。

## 启动和复盘

需要 Python 3.11.2。以下命令在仓库根目录运行。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app call replacement-neighborhood --role viewer --body '{"code":"A17","target":130}'
python3 -m unittest
docker compose up -d --build --wait
curl http://127.0.0.1:19811/health
```

服务 HTTP 的 `POST /session` 接受 `role` 和 `password` 并发放短期令牌。以 `Authorization: Bearer` 提交到 `POST /commands/<命令>`。`GET /commands` 列出当前权限范围。演示账号为 `admin`、`operator`、`viewer`，默认密码分别为 `admin-demo`、`operator-demo`、`viewer-demo`。

## 业务命令

| 模块 | 命令 | 用途 |
|---|---|---|
| 镜头范围 | `replacement-neighborhood` | 按拍摄节拍找可替换邻域，拒绝镜外候选。 |
| 备份实拍帧 | `scan-backup-frames` | 按同镜头及色盘筛选备份帧，对高遮挡保留缺帧原因。 |
| 亮卡测量 | `correct-luma` | 按当前机位测量用三分位分段线性插值，保留微暗纹精度，信号修订后返回未校准。 |
| 夜戏验光单 | `inspect-roll` | 按开验时白卡快照精确清点黑帧、区分两档近黑暗纹，并在一格复拍容量下选定保留帧；`get-inspection-order` 凭原单号恢复。 |
| 剪辑排序政策 | `rank-exposure-candidates` | 以测量误差、遮挡率及帧间距精排，显示每项惩罚。 |
| 候选剪辑包 | `resolve-edit-bundle` | 通过排名政策、白卡及帧版本再验后向剪辑交付引用。 |

在线算法采用白平衡分位插值、节拍邻域和遮挡惩罚。有效记录、修订证据和操作回执经 SQLite WAL 持久化；命令执行和审计提交在同一事务。接口可用相应 `get-*`、`browse-*` 和 `revisions-*` 命令复核旧值与修订来源。

## 夜戏验光单

`inspect-roll` 以原单号创建并出具一卷验光单，白卡读数在开验时写入订单快照；重复提交同一原单号和同一清单返回原单，不同清单返回 `duplicate_order`。清单可用聚合暗纹档：

```json
{
  "code": "ORDER-NIGHT-01",
  "card": "WARM-Q",
  "roll_code": "NIGHT-REEL-01",
  "total_frames": 240,
  "black_frames": 80,
  "reshoot_slots": 1,
  "bands": [
    {"code": "EDGE-FAINT", "luma": 0.30000008, "count": 16, "frame_code": "F-NIGHT-EDGE"},
    {"code": "CLOAK-MAIN", "luma": 0.30000016, "count": 144, "frame_code": "F-NIGHT-CLOAK"}
  ]
}
```

对黑/中/白 `0.3/0.5/0.8`，精确三分位映射得到 `0.0000002` 与 `0.0000004`，不再被六位小数舍入成同一个全黑值。该单的精确黑帧数为 `80`，两档暗纹共 `160` 格；`legacy_round6_black_frames` 保留旧接口“240 格全黑”的诊断结果。只有一格复拍容量时，验光单按覆盖格数、信号余量和确定性次序选择 144 格的 `CLOAK-MAIN`；示例链接了已登记帧 `F-NIGHT-CLOAK`。若不提供 `frame_code`，订单仍保留档位、读数和选择结果，复拍引用退化为档位编码。

若白卡更正为 `lower=0.30000010`，下一卷使用新卡快照时，16 格的 `0.30000008` 被钳到黑位，黑帧总数变为 `96`；144 格的 `0.30000016` 仍有非零校正值且复拍帧仍可见纹。原 `ORDER-NIGHT-01` 可通过 `get-inspection-order` 查回修订前白卡、80 个黑帧、两档亮度和同一复拍帧。需要模拟受理后中断时，可先调用 `open-roll-inspection`，恢复后用 `recover-roll-inspection` 或 `get-inspection-order` 取单。

`fixtures/day.json` 包含虚构业务样例、操作和预期响应。第二次运行 `seed` 保留在线修订。`demo` 使用独立临时数据库并逐步输出 JSON。

容器包含 API、HTTP 网关、后台检查、SQLite 一致性备份与审计处理。默认数据库为 `data/service.sqlite3`。本地操作与容器的配置方法见 [运行手册](docs/operating.md)。项目采用 [MIT License](LICENSE)。
