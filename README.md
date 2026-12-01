# 踏汐舞台·压力舞板信号拆分

把联体排练舞板的混合压力读数拆成左右区域脚步信号，给音响组生成触发对照表。

踏汐舞台互动装置组，7 人维护 4 套巡演压力舞板。排练时四个公共拉桥传感头同时感知左右舞板。技术员人工逐拍对照参考压力垫，把候选触发分别填入左右区。

- 空间串扰让独踩被登记为双区触发。
- 逐场换线后传感头权重变化，旧固定组合失准。
- 只有顺序触发清单的结果才可导入音响控制流程。

**上游** 四路去零的压力传感头读数，以及标定和留出阶段两块独立压力垫的参考值。

**下游** 音响编程员取得左右区强度、双触发候选、静默拍号与每个通道的 cue 清单。

## 业务接口

| 模块 | 接口 |
|---|---|
| 舞板读数版本 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV |
| 换板标定口径 | `GET /api/calibration-profile` 查询成对换板 CSV 的字段与门槛 |
| 压力解混运行 | `POST /api/runs` 提交异步计算，`GET /api/runs/{id}` 读取状态、结果和指标 |
| 左右区触发结果 | `GET /api/domain/sound-cues/{run_id}` 提供下游结构化数据，`GET /api/runs/{id}/csv` 导出明细 |
| 音响 cue 通道表 | `POST /api/runs/{id}/review` 复核签发，`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 审计 | `GET /api/audit` 读取导入、计算、签发、退回记录 |

## 模型与输入

**FastICA 两源分离与独立参考对齐**

仅用参考拍拟合两成分 FastICA。用参考压力垫的最大总绝对相关确定成分顺序，再用最小二乘固定符号、幅度与零点。留出拍独立计算每区 MAE。待处理拍的双区强度分别与阈值比较，交接表按左右通道排列。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 样本编号 | text |
| `split` | 阶段 | 参考 / 留出 / 待处理 |
| `bridge_1` | 传感头 1（mV） | -30–30 |
| `bridge_2` | 传感头 2（mV） | -30–30 |
| `bridge_3` | 传感头 3（mV） | -30–30 |
| `bridge_4` | 传感头 4（mV） | -30–30 |
| `left_ref` | 左参考压力 | -10–10 · 可空 |
| `right_ref` | 右参考压力 | -10–10 · 可空 |

运行参数 `trigger_force` 默认 1.6，范围 0.25–6。对比去零后两区的压力强度，达到阈值即列入该通道。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 换板标定换算

巡演换板后，正板读数不再与旧板同口径，但旧板的解混模型仍可靠。换板换算用少量成对拍把新板读数搬回旧板的原始空间，再交给旧板模型解压。

**成对拍与门槛**

- 参考拍：同一拍同时采到旧板与新板四路读数（`bridge_1`–`4` 与 `new_bridge_1`–`4`），用来拟合逐通道仿射映射。换线、反接、增益与零点偏移都由这条映射吸收。
- 留出拍：只采新板四路读数与左右参考压力垫，独立验收。
- 待处理拍：只采新板四路读数。
- 留出拍两区平均绝对误差**各不超过 0.2** 才启用换算；否则本次计算 `failed` 并给出最佳接法的两区 MAE。

**接法歧义即停算**

逐通道仿射无法区分通道，24 种接线分配都会参与拟合。凡是两区 MAE 都不超过 0.2 的接法都算「符合标定」。若两种符合标定的接法给待处理拍分出不同的左右压力，新板直接停算（`stopped`，cue 记为「停算」），不生成交接单；旧板照常解混，结果不受影响。

**旧板照常、结果注明所用标定**

普通解混运行不传 `base_dataset_id`，行为与此前一致；结果 `calibration.mode` 为 `board`。换板换算运行提交时同时给出成对数据集 `dataset_id` 与旧板数据集 `base_dataset_id`；结果 `calibration` 记录采用的接法（`wiring`）、逐通道斜率与零点、旧板模型快照、两区留出 MAE 与合格接法数，可据此复现。

**标定源更新使旧换算失效**

数据版本按 `lineage`（来源编号）分代，重新导入同一 `lineage` 会递增 `revision`。提交时固定当时的数据版本与内容哈希；运行过程中来源被更新、或提交时已存在更新版本，都会使本次计算失效（`failed`，注明「结果不生效」）。导入与结果落库按来源行加锁，同一时刻并发提交也不会让过期结果生效。

成对换板 CSV 字段（`GET /api/calibration-profile` 可查）：

| CSV 字段（按列序） | 含义 | 格式 |
|---|---|---|
| `sample_id` / `split` | 样本编号 / 阶段 | text · 参考 / 留出 / 待处理 |
| `bridge_1`–`4` | 旧板传感头 1–4（mV） | -30–30 · 仅成对参考拍必填 |
| `new_bridge_1`–`4` | 新板传感头 1–4（mV） | -30–30 |
| `left_ref` / `right_ref` | 左右参考压力 | -10–10 · 留出拍必填 |

最少 16 个成对参考拍、6 个新板留出拍及 1 个待处理拍；旧板数据集至少 40 个参考拍。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19503/healthz
```

API `http://127.0.0.1:19503`，OpenAPI 入口 `/docs`，数据库端口 `18003`（loopback）。
网关、FastAPI、计算 worker、MySQL 8、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计 |

```bash
curl -fsS http://127.0.0.1:19503/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `踏汐_双区压感复排_2026-11-29.csv` 的文件可从数据版本接口导出。换板演示的成对数据 `踏汐_换板标定_2026-12-07.csv` 同时登记。

1. 08:35 读取四路传感头桥式电压与独立压力垫。
2. 08:50 上传 240 参考拍、64 留出拍和 6 待处理 cue。
3. 09:03 提交 1.6 强度门槛的解混。
4. 09:05 对照留出 MAE 和两区对齐相关。
5. 09:10 核对 TX-P01 左区、TX-P02 双区和 TX-P03 静默。
6. 09:20 复核后交给音响员导入左右通道 cue 表。

换板后新增一步：对同拍采集新旧两块板，上传成对数据（`kind=calibration`），再以 `dataset_id` 取成对数据、`base_dataset_id` 取旧板数据提交换算。若留出两区 MAE 超过 0.2，或多种接法左右不一致，新板停算并保留旧板结果。

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- `backend/src/business` 存放数据生成、核心算法和业务交接（`separation.py` 旧板解混、`transfer.py` 换板标定），`models/routes/services` 管理存储、认证、任务和复核，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `backend/tests` 覆盖换板标定：换线反接恢复、留出验收、接法歧义停算与旧板不受影响。运行 `cd backend && python -m pytest tests -q`。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。
