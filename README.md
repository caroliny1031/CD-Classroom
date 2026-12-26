# CD Classroom · 私人书房

一位老师和一位学生共用的课程书房。老师在支持 MCP 的助手中备课、整理提问、保存课堂和发布教材。学生通过浏览器读书、查找原题、查看发布历史和继续上次阅读。支持多学科、分课程备课、教材分册及讲次关联。

![窗边的书桌](web/static/window.svg)

## 在自己的电脑上试用

安装 Python 3.12，下载并解压源码，在包含 `server.py` 的文件夹打开终端。Windows 使用 `py -3.12` 创建环境。

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe web/app.py
```

macOS 和 Linux 使用以下命令。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python web/app.py
```

打开 [本机书房](http://127.0.0.1:18746)，点击「申请关联设备」。保留原终端，在同一目录开第二个终端，运行与系统对应的一条命令，把 `CODE` 换成自己的申请编号。只批准自己认可的设备。

```text
.venv\Scripts\python.exe web/app.py approve CODE
.venv/bin/python web/app.py approve CODE
```

回到原浏览器，点击「打开书房」。首次启动是空书架。申请 15 分钟内有效，普通设备授权 30 天。关闭第一个终端会停止网页，重新运行启动命令即可。

## 接入老师的 AI 助手

在支持本地 stdio MCP 的客户端添加服务器。把以下两处路径换成实际的绝对路径，Windows 使用 `.venv/Scripts/python.exe`。不同客户端的外层配置名称可能不同。

```json
{
  "mcpServers": {
    "classroom": {
      "command": "/absolute/path/CD-Classroom/.venv/bin/python",
      "args": ["/absolute/path/CD-Classroom/server.py"]
    }
  }
}
```

重载客户端后，可以直接向助手说：

> 用 Classroom 建一门语言学科的英语课，写一篇《第一章 · 自我介绍》，用三级标题 `### 01 初次见面`。发布为 published 文档，放入《英语入门》主教材第一章，关联第 1 讲。然后列出课程目录。

工具调用顺序为 `create_course` → `save_document`（填 courses 和 state）→ `shelve_document`（section 为 text，position 为 1，lectures 为 [1]）→ `course_catalog`。案例或实验使用 case 或 practice，填写相同讲次即可互相跳转。下课时用 `save_lesson` 保存课堂和教师摘要，下一次用 `resume_teaching` 续课。修订时传最新版本的 previous 编号和完整正文。

## 数据与部署

- 每份安装对应一间书房。所有已批准设备共享已发布教材、课堂正文和素材原文。教师笔记和草稿仅供 MCP 端使用。仅将 MCP 接到受信任的客户端。网页端只读，未包含在线作答或批改页面。
- 默认数据保存在项目下的 `data/`。可以给网页和 MCP 同时设置 `CLASSROOM_DATA` 指向同一个绝对目录。分享时只发送原始源码包，避免打包运行后的数据目录。
- 在虚拟环境中运行 `python server.py backup`，生成教学库快照和 JSON 导出，保留 30 天。需要定时备份时自行安排任务。恢复前停止网页和 MCP，备份当前数据，再用快照替换 `data/classroom.db`。设备授权独立存放。
- 默认只在本机运行。远程访问需自行配置 HTTPS 反向代理，保留 Host，限制 `/pair` 请求频率，并把 `CLASSROOM_ORIGIN` 设为完整 HTTPS 站点地址。无需开放 MCP 端口。
- 在虚拟环境中分别运行 `python check.py` 和 `python web/check_web.py` 验证安装。测试使用临时库。
