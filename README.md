# WinTray Console

用户态 Windows 托盘工具：本机音量控制 + 前台窗口管理，带一个浏览器控制台。

不加载内核驱动、不注册系统服务、不写开机自启项。安装后是一个普通桌面程序，托盘常驻，
退出即完全停止。

![控制台](docs/preview-dashboard.png)

---

## 一、功能

| 模块 | 说明 |
|---|---|
| 音量控制 | 读取/设置主音量、静音、一键锁定 0%。锁定状态由后台守卫线程每秒校正一次，解除后立即停止校正 |
| 前台窗口 | 显示当前前台窗口的标题、进程名、PID、窗口类 |
| 窗口栈 | 按 Z 序取顶层窗口与底层窗口，可分别关闭 |
| 窗口列表 | 最多列出 12 个可管理窗口，逐个关闭；受保护进程的按钮置灰 |
| 控制台 | 浏览器访问，口令登录，会话 Cookie，失败限速，全部操作写审计日志 |

**窗口关闭策略**：默认向目标窗口投递 `WM_CLOSE`，让程序走正常退出流程（提示保存等）。
勾选"强制结束"才调用 `TerminateProcess`。

**受保护进程**：`explorer.exe`、`winlogon.exe`、`csrss.exe`、`dwm.exe` 等系统进程，
以及 `Progman`/`Shell_TrayWnd` 等外壳窗口，一律不进入可操作列表，接口层再次校验。

---

## 二、目录结构

```
WinTrayConsole/
├── app/
│   ├── config.py        配置读写（%LOCALAPPDATA%\WinTrayConsole\config.json）
│   ├── security.py      PBKDF2/bcrypt 口令哈希、内存会话、登录限速
│   ├── volume.py        Core Audio API 封装（pycaw + comtypes）
│   ├── window.py        Win32 窗口枚举与关闭（pywin32 + psutil）
│   ├── server.py        Flask 路由与鉴权
│   ├── tray.py          pystray 托盘
│   ├── main.py          入口：启动 Web 线程 + 音量守卫 + 托盘
│   └── web/
│       ├── templates/   login.html、index.html
│       └── static/      style.css、app.js
├── packaging/
│   ├── app.spec         PyInstaller 打包配置
│   ├── installer.iss    Inno Setup 安装脚本
│   └── app.ico          程序图标
├── tests/test_app.py    跨平台逻辑测试（假后端）
├── build.bat            一键构建
├── requirements.txt
└── run.py
```

---

## 三、开发运行

```bat
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

启动后托盘出现图标，双击打开 `http://127.0.0.1:25250/`。

调试时可加 `--no-tray` 只跑控制台，`--port 8080` 临时改端口。

修改口令（会写入配置文件的哈希，不保留明文）：

```bat
WinTrayConsole.exe --set-password "新口令"
```

首次运行若未设置口令，会用内置初始口令生成哈希。**部署到公网前务必改掉。**

---

## 四、构建

需要一台 Windows 机器，装好 Python 3.11+ 与 [Inno Setup 6](https://jrsoftware.org/isdl.php)。

```bat
build.bat
```

产物：

```
dist\WinTrayConsole.exe                  单文件程序
dist\WinTrayConsole-Setup-1.0.0.exe      安装包
```

`build.bat` 只做三件事：装依赖 → PyInstaller → Inno Setup，不写注册表、不装服务。

安装包行为：

- 装到 `%LOCALAPPDATA%\Programs\WinTrayConsole`，不需要管理员权限
- 创建开始菜单快捷方式
- 桌面快捷方式、开机自启均为**可选项且默认不勾选**
- 卸载时结束进程，并清理 `%LOCALAPPDATA%\WinTrayConsole`

---

## 五、控制台部署

默认 `0.0.0.0:25250`。要在公网用域名访问，前面必须有一层 HTTPS 反代，
否则口令和 Cookie 会明文过网。

Nginx 示例：

```nginx
server {
    listen 443 ssl http2;
    server_name fucksb.520world.top;

    ssl_certificate     /etc/letsencrypt/live/fucksb.520world.top/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/fucksb.520world.top/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:25250;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

反代到本机时，把 `config.json` 里的 `behind_https_proxy` 改为 `true`，
这样 Cookie 会带 `Secure` 标记，并启用 `X-Forwarded-For` 取真实 IP。

设置 `allowed_ips` 可限定来源，例如 `["1.2.3.4", "10.0.0.0/8"]`（当前实现按精确 IP 匹配）。

---

## 六、安全性说明

已实现：

- 口令只存 bcrypt（缺失时退回 PBKDF2-SHA256，26 万轮），不存明文
- 会话为内存随机 Token，HttpOnly + SameSite=Lax，可配 Secure，进程退出即失效
- 登录失败 6 次 / 10 分钟，按 IP 临时封禁
- 写操作校验 `Origin`，阻止跨站提交
- 请求体限制 16 KB
- 所有关闭窗口、改音量、改锁定操作记入 `logs\agent.log`

需要注意：

- 控制台口令是唯一防线，**必须**换成高强度独立口令，不要与其它服务复用
- 这个工具能关闭本机窗口，暴露到公网等于把操作权交出去；优先只绑内网或用 VPN
- 不要在多人共用的机器上安装；托盘图标点击"退出"即彻底停止
- 日志含 IP 与操作记录，按需定期清理

---

## 七、卸载

控制面板 → 程序和功能 → WinTray Console，或运行开始菜单里的卸载项。
不留驱动、不留服务、不留自启项。

---

## 八、测试

```bash
pip install pytest
pytest tests -q
```

测试用假音量/假窗口后端，验证鉴权、限速、锁定逻辑、窗口关闭路由，
可在 Linux/macOS 上跑。
