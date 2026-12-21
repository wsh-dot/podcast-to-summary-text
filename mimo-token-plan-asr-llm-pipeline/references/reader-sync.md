# 阅读器同步与备份

## 使用

图文速览的三视图和四视图都内嵌 `reader_sync.js`。下载文件可离线阅读。独立精编 HTML 保持原样。

1. 打开右上角「同步与备份」。未登录时没有后台请求，旧版收藏和笔记仍可读取。优先导出一份 JSON，保管好其中的明文笔记。
2. 注册阅读账号并确认邮箱。请单独设置密码。项目控制台的登录账号与阅读账号分开。默认邮件只发给 Supabase 项目成员。其他邮箱可由项目管理员在 Authentication → Users → Add user → Create new user 开通，或配置自己的 [SMTP](https://supabase.com/docs/guides/auth/auth-smtp)。
3. 首次登录时如需带入已有数据，勾选「合并并上传当前本机收藏和笔记」。不勾选时原数据留在未登录空间。手机和电脑打开同一报告，各自登录同一阅读账号。不同报告需分别登录。
4. 登录后每次修改先写浏览器存储，停顿约一秒后同步。前台每 30 秒检查一次，恢复联网、重新打开和返回前台时也会检查。页面关闭后，下次打开再同步。可暂停自动同步或立即同步。
5. 同一条笔记出现并发修改时，在面板中查看各版本，选择保留或合并。未决版本保存在发生冲突的设备上，JSON 也包含它们。清空笔记和取消收藏均为带版本的空值，避免旧副本复活。
6. 恢复 JSON 时检查报告编号、字段、类型和大小。收藏取并集，不同笔记保留为待处理版本。登录状态下会先询问是否合并。Markdown 适合阅读，恢复应使用 JSON。

## 数据边界

- 仅主动登录后通过 HTTPS 向所示 Supabase 项目发送身份验证请求、报告指纹、字段编号、版本、收藏状态和笔记。不会自动发送音视频、转写、摘要和访谈正文。项目管理员有数据库管理权限，云端笔记未做端到端加密。
- 浏览器按项目、报告和用户隔离离线数据及会话。退出会切换回本机空间，保留此账号本地副本以便再次登录。公用设备不宜登录。若禁止本地存储，请离开页面前导出 JSON。离线阅读须保存 HTML，普通视频还需保留同级资产目录。
- 不把密码、会话或密钥写入备份。禁止在公开文件里放置管理令牌、服务端密钥或数据库密码。浏览器使用 [publishable key](https://supabase.com/docs/guides/getting-started/api-keys)，所有云端权限由 [RLS](https://supabase.com/docs/guides/database/postgres/row-level-security) 限制。

## 使用自己的项目

仓库示例使用已配置的项目。若需独立部署，请在新 Supabase 项目 SQL Editor 中执行一次 [reader-sync.sql](reader-sync.sql)，确保 Data API 暴露 public schema。开启 Email 登录和邮箱验证，在 Authentication → URL Configuration 设置自己的 Site URL。生成 HTML 的进程同时设置 `SLICES_SUPABASE_URL`（形如 `https://<项目编号>.supabase.co`，无尾斜线）和 `SLICES_SUPABASE_PUBLISHABLE_KEY`。重新渲染后核对面板中的服务域名。不同项目之间用 JSON 迁移。不要将其他项目的凭据用于默认服务。

## 验证

使用专门的浏览器环境。验证未登录离线、旧版存储、拒绝错误报告的 JSON、不同账号隔离、双端并发修改、断网重连、暂停恢复、会话续期和取消收藏。仓库的 `tools/check_reader_sync.py` 是可选的真实网络测试，会修改测试账号数据。仅使用两个全新的临时阅读账号。将两组邮箱和密码以二元数组的 JSON 列表通过 `READER_TEST_USERS` 临时传入，`QA_DIR` 指向独立测试目录。默认打开仓库本地示例，`READER_URL` 可指定已部署的同一示例。测试截图可能包含测试邮箱，不提交到仓库。
