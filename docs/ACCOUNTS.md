# 私有账号与运维 / Private accounts and operations

浏览器通过站点登录。已有密码账号使用原用户名和密码，弱密码首次登录需要更新。旧令牌用户在登录页选择激活，输入原工作区用户名及一次性凭据，再设置新密码。初次导入的令牌有效期为 72 小时。过期可联系维护者签发激活码。公开注册及邮件找回当前关闭。

Sign in with an existing password, or select activation if you were issued a legacy workspace token or activation code. The initial activation window is 72 hours. Contact the maintainer for access or a password reset.

新密码默认至少 15 个字符。账号升级撤销旧会话，旧短密码可用于受限改密。未提交的敏感作答和实践记录默认为页面会话保留。在账号与隐私中允许后，可在同一标签页恢复最多 30 分钟。粘贴资料须明确勾选才缓存。刷新后须重新选择未保存附件。退出和自然过期会清除敏感草稿。

New passwords require at least 15 characters by default. The identity migration revokes prior sessions and lets users with a short legacy password sign in to replace it. Sensitive answer and practice drafts stay in the page session by default. Account privacy settings allow same-tab recovery for up to 30 minutes. Pasted excerpts require explicit opt-in. Select unsaved attachments again after reloading. Sign-out and session expiry clear sensitive drafts.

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

`backup-set` 在同一个私有目录生成独立账号快照和绑定工作区归档。工具先获取全部工作区模型和写入锁，再获取账号写入锁，捕获期间不提交学习和账号变更。维护窗口有助于减少用户等待。把输出的清单摘要独立保存，`restore-check-set` 会核对摘要并在临时目录演练恢复。

`backup-set` writes separate identity and workspace archives into one private directory. It takes all workspace model and write locks and then reserves the identity writer before capturing sequential SQLite snapshots. Schedule a maintenance window to limit user wait times. Store the printed manifest digest separately. `restore-check-set` verifies the digest and rehearses recovery in a temporary directory.

Quiz corrections use `python -m learning_services.quiz_corrections --workspace PATH --note NOTE_ID --question 1 --correction PRIVATE.json`. The private JSON has `reason` and `replacement` fields. The replacement is a validated bilingual four-choice question. The stored correction is bound to the original frozen content, and retakes substitute the reviewed entry while old selected answers remain in place.
