# 本机运行模式（推荐）

GitHub 托管执行器会从其自身的云端 IP 登录复旦 WebVPN；当 UIS 要求交互式核验时，不能由你本机浏览器的登录会话代替。这个模式把登录和抓取固定在你的电脑上，而 GitHub 只保存加密后的结果并继续托管 GitHub Pages。

## 一次性准备

1. 在这台电脑安装 Python 3.12，以及可信来源的 `ffmpeg`，重新打开 PowerShell 后确认 `ffmpeg -version` 有输出。
   如果是 winget 的便携版且 `ffmpeg` 没有加入 PATH，可以把 `ffmpeg.exe` 的完整路径写入 `.env` 的 `FFMPEG_PATH=`，无需更改系统设置。
2. 在仓库根目录复制 `.env.example` 为 `.env`，填写自己的 UIS、动态口令 Base32 密钥、课程、模型和邮件配置。`.env` 已被忽略，绝不能提交或发送给他人。动态口令需在 UIS 个人中心的“账号安全 → 动态口令”中绑定后获取；它是新版本自动完成二次验证所必需的。
3. 在可访问 GitHub 的网络下运行：

   ```powershell
   .\scripts\local\run-local.ps1 -Bootstrap
   ```

   此命令创建 `.venv` 并安装 Python 依赖。首次真正处理录播时还会下载 ASR 模型；如果校园网络无法下载 GitHub 文件，请在可访问 GitHub 的网络下先完成一次启动。
   如果 Python 没有加入 PATH，请提供它的完整路径，例如 `-PythonExe 'D:\Tools\Python\python.exe'`。

## 日常运行

连接校园网或复旦官方 VPN 后，在仓库根目录运行：

```powershell
.\scripts\local\run-local.ps1
```

脚本会在首次运行时从 `data` 分支恢复已有进度，完成后只把加密分片推送到 `data` 分支。GitHub Pages 保持可用，但不会获得你的 UIS 密码或明文课程内容。

首次推送如果 Git 提示认证，请在系统的 Git Credential Manager 中按提示登录 GitHub。不要把 GitHub PAT 写进 `.env` 或脚本。

## 定时执行

在 `.env` 配好并已经至少成功手动运行一次后，创建每日 19:36 的 Windows 定时任务：

```powershell
.\scripts\local\install-schedule.ps1
```

也可以指定时间：

```powershell
.\scripts\local\install-schedule.ps1 -Time 20:00
```

电脑必须保持开机，且任务执行时网络已经连接校园网或复旦官方 VPN。若当时需要人工 UIS 验证，任务会安全失败；请先在官方页面完成验证后再运行，不要尝试规避验证。

## 仅同步结果

如果抓取已经完成、但 GitHub 暂时无法访问，可在恢复 GitHub 连接后单独同步：

```powershell
.\scripts\local\run-local.ps1 -SyncOnly
```
