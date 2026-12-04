# 私有账号与运维 / Private accounts and operations

浏览器通过站点登录。已有密码账号使用原用户名和密码，弱密码首次登录需要更新。旧令牌用户在登录页选择激活，输入原工作区用户名及一次性凭据，再设置新密码。初次导入的令牌有效期为 72 小时。过期可联系维护者签发激活码。公开注册及邮件找回当前关闭。

Sign in with an existing password, or select activation if you were issued a legacy workspace token or activation code. The initial activation window is 72 hours. Contact the maintainer for access or a password reset.

新密码默认至少 8 个字符。系统拒绝常见弱密码。维护者可设置 `STUDY_AUTH_MIN_PASSWORD_LENGTH`，范围为 8 至 128。首页问题草稿与课内作答可在同一个标签页、重新登录同一个账号后继续。粘贴资料默认只保留在页面内存中，用户可主动允许本标签页恢复摘录。刷新后须重新选择未保存附件。主动退出会清除草稿。

New passwords require at least eight characters by default and cannot be a common weak password. Operators can set `STUDY_AUTH_MIN_PASSWORD_LENGTH` to a value from 8 to 128. Question and answer drafts can resume after reauthentication to the same account in the same tab. Pasted excerpts stay in page memory unless the learner opts into recovery in that tab. Select unsaved attachments again after reloading. Signing out clears local drafts.

| 独立账号数据 / Identity data | 内容 / Contents |
| --- | --- |
| `users`, `workspace_bindings` | PBKDF2 passwords and fixed workspace bindings. 用户状态、密码哈希与固定工作区。 |
| `auth_sessions`, `auth_settings` | Hashed session identifiers, expiry and CSRF state. 会话摘要、时限及 CSRF。 |
| `legacy_imports`, `auth_activation` | Import journal and expiring one-time activation digests. 导入记录及限时激活摘要。 |
| `auth_throttle`, `auth_events` | Bounded throttle windows and recent authentication events. 限流窗口与近期认证事件。 |

The runtime keeps both application databases at the existing workspace path. It maps a session to that path server-side. Cookies are secure, host-only, HTTP-only, and expire after two hours idle or twelve hours absolute by default. Authentication requests require the configured exact origin and a custom header. Authenticated writes also require CSRF. MCP continues to work with local workspace access.

| HTTP | 用途 / Purpose |
| --- | --- |
| `GET /`, `GET /login`, `GET /app` | Public login and gated workspace. |
| `POST /v1/auth/login`, `POST /v1/auth/activate` | Authenticate or consume an activation credential. |
| `GET /v1/auth/session` | Session identity and in-memory CSRF value. |
| `POST /v1/auth/password/change` | Verify the current password and rotate all sessions. |
| `POST /v1/auth/logout`, `POST /v1/auth/logout-all` | Revoke one session or all sessions. All-device sign-out verifies the password. |

Run these commands as the service account with `STUDY_WEB_ROOT` and `STUDY_AUTH_DB` configured. Passwords use the private terminal prompt.

```sh
study-path-auth init
study-path-auth migrate-legacy --dry-run
study-path-auth migrate-legacy --apply
study-path-auth user list
study-path-auth user add Student
study-path-auth user reset-password Student
study-path-auth user disable Student
study-path-auth user enable Student
study-path-auth user revoke-sessions Student
study-path-auth user set-quota Student unlimited
study-path-auth user repair Student
study-path-auth user issue-activation Invite
study-path-auth backup /data/backups/auth/accounts-current.db
study-path-auth restore-check /data/backups/auth/accounts-current.db
study-path-auth backup-set /data/backups/private-set-2026-12-04
study-path-auth restore-check-set /data/backups/private-set-2026-12-04 --expected-sha256 <separately-retained-digest>
```

Production uses `STUDY_AUTH_MODE=accounts` and `STUDY_AUTH_DB=/data/auth/accounts.db`. Automatic first boot with `STUDY_AUTH_IMPORT_LEGACY=1` validates the existing workspaces before writing the independent database. Run the dry run before the first deployment when an operations terminal is available. A persistent initialization marker prevents silent recreation after database loss. Retain old configuration in restricted storage during cutover, then retire it. Account mode authenticates via the account store. Cached Basic headers carry no authority and Bearer requests are rejected. Use `STUDY_AUTH_LOCAL_HTTP=1` only for an explicit loopback test.

备份应与学习工作区归档分开。账号快照移除会话、CSRF 密钥和待用激活摘要。将归档复制到受控的加密异地位置，并记录独立 SHA-256。用隔离目录核验恢复，切换前核对最新停用状态、已轮换密码及学习账本。不要将旧归档直接覆盖生产账号库。确需回滚时先停止写入，保全当前账号状态及各工作区数据库，用维护窗口处理旧版本无法识别的新账号。旧二进制直接接回旧密钥会绕过已实施的账号状态变更。

`backup-set` 在同一个私有目录生成独立账号快照和绑定工作区归档，记录文件摘要及账号与工作区对应关系。执行前暂停 Web、MCP 和账号管理写入，各数据库由 SQLite 依次取快照。把输出的清单摘要独立保存，`restore-check-set` 会核对摘要并在临时目录演练恢复。

`backup-set` writes separate identity and workspace archives into one private directory with the binding map and checksums. Pause Web, MCP, and account administration writes first. SQLite snapshots are taken in sequence. Store the printed manifest digest separately. `restore-check-set` verifies the digest and rehearses recovery in a temporary directory.

Quiz corrections use `python -m learning_services.quiz_corrections --workspace PATH --note NOTE_ID --question 1 --correction PRIVATE.json`. The private JSON has `reason` and `replacement` fields. The replacement is a validated bilingual four-choice question. The stored correction is bound to the original frozen content, and retakes substitute the reviewed entry while old selected answers remain in place.
