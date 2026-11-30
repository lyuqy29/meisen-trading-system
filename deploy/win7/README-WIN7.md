# 溜溜交易手册 · 看板 —— Windows 7 便携部署包

不用装 Python、不用管理员权限、不用联网安装依赖。解压即用。

包内结构：

```
liuliu-dashboard-win7\
├── start.cmd                 启动（双击）
├── install-autostart.cmd     设为开机自启
├── uninstall-autostart.cmd   取消自启
├── run-hidden.vbs            自启用的隐藏启动器（别删）
├── start-hidden.cmd          自启入口（别删）
├── runtime\                  Python 3.8.10 便携运行时
├── dashboard\                看板代码
└── plans\                    交易计划 md
```

## 一、系统要求

| 项目 | 要求 |
|---|---|
| 系统 | **Windows 7 SP1**（32 位或 64 位均可） |
| 运行时 | 本包已自带 Python 3.8.10，**无需安装** |
| 浏览器 | **Chrome 109** 或任意 Chromium 内核浏览器（Win7 上最后一个 Chrome 版本就是 109） |
| 补丁 | 建议装 **KB2999226**（Universal C Runtime）。缺它时 Python 可能报缺少 ucrtbase.dll |

> ⚠️ **IE / 老版 360 极速内核**跑不了这个页面。必须用 Chrome 109 或 Firefox ESR 115。

## 二、为什么是 Python 3.8

Python 官方从 **3.9 起不再支持 Windows 7**（安装包直接拒绝安装）。
3.8.10 是**最后一个能跑在 Win7 上的官方版本**，本包内置的就是它。

看板代码已按 3.8 实测通过：全部接口（量价时空分析、自选对比、持仓、日内做T、支撑位、交易计划）在 3.8.10 下均正常返回。

## 三、第一次运行

1. 把整个 `liuliu-dashboard-win7` 文件夹解压到**英文路径**下，例如：
   `D:\liuliu-dashboard-win7\`
   （中文路径一般也行，但如果遇到奇怪的报错，先换成英文路径试）
2. 双击 **`start.cmd`**
3. 窗口里出现 `看板已启动: http://127.0.0.1:8777` 后，
   用 Chrome 打开 **http://127.0.0.1:8777**
4. 关闭窗口即停止服务

换端口：先打开 cmd 执行 `set PORT=9000`，再运行 `start.cmd`。

## 四、设为开机自启（可选）

双击 **`install-autostart.cmd`**（不需要管理员）。

它做的是往注册表写一条当前用户的启动项：

```
HKCU\Software\Microsoft\Windows\CurrentVersion\Run
  liuliu-trading-dashboard = "wscript.exe" "<包路径>\run-hidden.vbs"
```

登录时由 `wscript.exe` 静默拉起，**不弹黑窗**。

- 想立刻测试而不重启：`wscript.exe "包路径\run-hidden.vbs"`
- 取消自启：双击 `uninstall-autostart.cmd`
- 如果挪动了文件夹位置，**需要重新运行一次 `install-autostart.cmd`**（注册表里存的是绝对路径）

## 五、数据和日志在哪

| 内容 | 位置 |
|---|---|
| 自选池 | `dashboard\data\watchlist.json` |
| 持仓 | `dashboard\data\positions.json` |
| 交易计划 | `plans\*.md`、`dashboard\data\ms_plans.json` |
| 运行日志 | `dashboard\logs\dashboard.log`（自启模式下才写） |

备份就拷这三个地方。日志是 GBK 编码（Win7 中文控制台默认），用记事本直接看即可。

## 六、常见问题

**打不开页面**
- 窗口里要出现「看板已启动」才算成功；没出现就看报错
- 确认端口没被占用：`netstat -ano | findstr ":8777"`
- 服务只监听本机（127.0.0.1），**局域网别的电脑访问不了**，这是设计如此

**页面能开但数据是空的 / 显示「行情接口被限流」**
- 看板取的是腾讯的免费行情接口，有反爬限制，偶尔会被拦
- 程序内置了双通道自动切换（主入口被拦会走备用），等 10—30 分钟通常自动恢复
- 盘前盘后、周末、节假日没有新增分时数据属正常

**自启后没反应**
- 打开 `dashboard\logs\dashboard.log` 看有没有新的 `--- autostart begin ---`
- 没有 = 注册表启动项没生效；有报错 = 看报错内容
- 确认 `runtime\python.exe` 和 `dashboard\server.py` 都还在原地

**32 位 Windows 7**
本包的 `runtime\` 是 64 位。如果是 32 位系统，换掉这一个文件夹即可：
1. 下载 <https://www.python.org/ftp/python/3.8.10/python-3.8.10-embed-win32.zip>
2. 解压后覆盖替换整个 `runtime\` 文件夹（保证 `runtime\python.exe` 存在）
3. 其余文件不用动

**想搬到别的机器**
整个文件夹拷过去就行，注册表自启需要在新机器上重新 `install-autostart.cmd`。

## 七、它和「技能」的关系

这个包只是**看板**（浏览器界面）。DSH 的技能（`SKILL.md` + `references/`）是另一回事，装在 DSH 的 skills 目录里，跟这个包无关。

## 八、免责

课程体系的纪律化工具，**所有输出都是「按该体系条件的判断」，不构成投资建议**，
不预测点位、不承诺收益。模型不是 100% 胜率。
