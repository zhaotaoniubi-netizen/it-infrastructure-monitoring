# Beacon 基础设施监控与自动工单实验

这是独立的个人项目。调度、遥测和路线规划三个服务都是本机模拟端点，适合用来演示故障确认、告警去重和恢复判断。默认在本机生成测试数据。

## 一分钟上手

1. 从仓库主页选择 **Code → Download ZIP**，再完整解压。只想看演示时，用 Chrome 或 Edge 打开 `docs/Beacon_Demo.html`。回放可以暂停、拖动进度条和切换中英文。
2. 要自己制造一次故障，电脑先准备 Python 3.10 或更新版本。Windows 直接双击 `start-windows.cmd`。如果习惯在终端操作，在解压后的目录里运行 `py -3 run.py --open`。Ubuntu 使用 `python3 run.py --open`。本机模式不用安装其他包。
3. 浏览器进入 [本机控制台](http://127.0.0.1:8787/)。等三个服务全部变绿，在右侧选择 Dispatch API，点「演练 12 秒」。
4. 第一次和第二次失败时状态为「待确认」。连续第三次失败后出现一张工单。继续失败不会重复开单。点底部的事件编号，可以看到首次异常、确认时间和恢复记录。
5. 模拟端点在 12 秒后恢复。第一次成功后进入「恢复中」，第二次连续成功才关闭工单。若要练习手动操作，选择 Route planner，点击「持续故障」，等出现工单后再点「立即恢复」。
6. 演示完成后在终端按 Ctrl+C。关闭浏览器标签不会结束后台进程。再次打开时，历史记录会保留在 `data/beacon.db`。

## 怎么读面板

| 看到的内容 | 含义 |
| --- | --- |
| 红点或红条 | 一次真实 HTTP 请求失败，演练时模拟端点返回 503 |
| 灰条 | 还没有足够的历史样本 |
| 绿色服务仍显示低于 100% | 当前已经正常，最近最多 60 次检查中仍有失败记录 |
| 平均恢复时间 | 从确认故障开单到确认恢复关单的平均时长，进行中的工单不参与平均 |
| 同步列为本地 | 当前只写入 SQLite，不会向 ServiceFlow 发送任何工单 |
| 同步列为待重试 | 已启用 ServiceFlow，接口请求未成功，系统会保留记录并退避重试 |

## 第二阶段再上 Docker

先关闭使用 8787 端口的 Python 版，确保 Docker Desktop 或带 Compose v2 的 Docker 已启动。在项目根目录执行下列命令。首次构建需要联网下载镜像和 Maven 依赖。

```powershell
python tools/configure.py
docker compose config --quiet
docker compose up -d --build
docker compose ps
python tools/smoke.py --stack
```

如果 Windows 只识别 `py`，请把上述 `python` 替换为 `py -3`。Ubuntu 通常用 `python3`。

- [监控台](http://127.0.0.1:8787/) 顶部会显示 MySQL 和 ServiceFlow。这个模式使用独立数据库，本机版历史不会自动导入。
- [工单接口](http://127.0.0.1:8080/api/tickets) 可以看见自动生成的工单，恢复后状态应为 CLOSED。打包的是 ServiceFlow 后端，使用自带的 H2 工单库。
- [Prometheus 告警](http://127.0.0.1:9090/alerts) 显示监控进程是否可访问、是否存在已确认故障，以及同步是否积压。
- [Grafana](http://127.0.0.1:3000/d/beacon-lab) 使用账号 `admin`，密码在项目根目录生成的 `.env` 中，字段名是 `GRAFANA_PASSWORD`。不要上传这个文件。
- 停止整套服务可执行 `docker compose down`，默认保留数据库。

## 遇到问题

| 症状 | 处理 |
| --- | --- |
| 双击后看不到网页 | 在解压目录打开终端，执行 `py -3 --version` 检查版本，再运行 `py -3 run.py --open` 查看报错 |
| 提示端口被占用 | 本机版可运行 `py -3 run.py --port 8790 --open`，然后进入 [8790 端口](http://127.0.0.1:8790/) |
| 控制台只有播放条 | 你打开的是录制版本。要发起新的故障，运行 `run.py` 再进本机控制台 |
| 工单迟迟没有远程编号 | 先确认启用了 Docker 版，再执行 `docker compose logs --tail=80 beacon serviceflow`。默认本机版只有本地编号 |
| 想重新做一遍实验 | 运行 `python run.py --db data/new-demo.db --open`，可以切换到另一份本地数据库，原记录保留 |

## 复现测试

在项目根目录运行以下命令。第二条命令会启动临时服务，制造一次故障并检查工单是否关闭。

```bash
python -m unittest discover -s tests -v
python tools/smoke.py
```

参见[故障判断与工单同步](docs/design.md)和[验证记录](docs/verification.md)。项目开发使用了 AI 辅助。
