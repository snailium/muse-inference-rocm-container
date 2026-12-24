# mqtt2ha 安全性审查报告

**审查对象**：`https://github.com/snailium/mqtt2ha`，HEAD `2c289f6`（`fix(round5)`）  
**方法**：通读全部 Go 源码、`Dockerfile`、CI/Release 工作流与迁移脚本；静态验证可疑点。  
**限制**：本环境无 Go 工具链、无法下载工具链，故未本地复跑 `go test -race` / `govulncheck`；未连真实 broker/Home Assistant 验证。以下结论以代码静态证据为准，HA 模板沙箱细节未联网核实（见 #1 的定级说明）。

> 该项目已做过多轮审计修复（P0/P1、round2–5：CSRF、POST-only、导入校验、黑名单边界、锁定期 TTL 等），本次发现的多数问题是**设计层面的信任边界与默认配置**，而非已修补的低级漏洞。

## 汇总

| # | 问题 | 等级 |
|---|---|---|
| 1 | MQTT 字段名未转义拼入 HA Jinja `value_template` | **高** |
| 2 | Web UI 默认无认证、绑全部接口，CSRF 可被未认证者获取 | **高** |
| 3 | 配置加载失败时 fail-open 回退到无认证默认值 | **高** |
| 4 | `auto` + 订阅 `#`：任意 MQTT 发布者可伪造/污染设备 | **高** |
| 5 | 伪造自发现消息可永久拉黑合法设备 | **中高** |
| 6 | MQTT 仅明文，无 TLS 支持 | **中** |
| 7 | 多处无界输入 / 无超时，DoS 面 | **中** |
| 8 | Import multipart 磁盘 DoS + 校验不完整 | **中** |
| 9 | YAML 后端文件名碰撞 + 加载不校验 component/status | **中** |
| 10 | 认证/CSRF 加固不足（仅按 IP 锁定、全局静态 CSRF） | **低-中** |
| 11 | 错误信息泄露、未认证导出敏感元数据 | **低** |
| 12 | SQLite `UpdateEntity` 静默丢弃 `component` | **低** |
| 13 | MQTT ClientID 可预测，可踢掉真实客户端 | **低** |
| 14 | 凭据明文 + 文件权限过宽 | **低** |
| 15 | 镜像/发布供应链未 pin digest、Release 未跑 govulncheck | **低** |

---

## 1. 【高】MQTT 字段名未转义拼入 HA Jinja `value_template`

**位置**：`discovery.go:29-37`（`valueTemplateFor` / `binaryValueTemplate`），调用链 `mqtt.go:onData → inferDevice → guessEntity → BuildDiscovery`。

```go
return fmt.Sprintf("{{ value_json.fields.%s | default(value_json.%s) }}", field, field)
```

字段名直接来自 MQTT JSON 的 key（`infer.go:31-36,60-67`），**未做任何白名单/转义**，而 `sanitize()` 只用于 `unique_id`。因此字段名本身就是 Jinja 表达式的一部分：

```python
# 模拟 valueTemplateFor(field)
"a.b"          -> {{ value_json.fields.a.b | default(value_json.a.b) }}
"x | string"   -> {{ value_json.fields.x | string | default(value_json.x | string) }}
"x.__class__"  -> {{ value_json.fields.x.__class__ | default(value_json.x.__class__) }}
"x['y']"       -> {{ value_json.fields.x['y'] | default(value_json.x['y']) }}
```

**理由**：任意能向 broker 发布 JSON 的客户端（默认订阅 `#`，见 #4）即可让 HA 在每次状态更新时求值攻击者构造的 Jinja 表达式——至少可篡改/破坏实体、造成 HA 模板错误 DoS；若 HA 模板命名空间暴露 `states`/`config` 等全局量，还可读取 HA 状态。是否能经 dunder 逃逸沙箱取决于 HA 的 `SandboxedEnvironment` 配置，本次未核实，故定为**高**而非断言 RCE。导入（`web.go:500-515`）与 YAML 加载（`yamlstore.go:148-271`）同样未校验 `field`，可经 Web/YAML 路径复现。

**修复**：

- 在 `inferDevice` / `BuildDiscovery` 入口强制 `^[A-Za-z_][A-Za-z0-9_]*$`，非法字段跳过并记录日志；导入与 YAML 加载复用同一校验。
- 更稳妥：改用下标形式并对字段做 JSON 字符串转义，如 `value_json.fields["<escaped>"]`，彻底脱离标识符语法。
- 对 `field` 长度设上限（如 64 字节）。

## 2. 【高】Web UI 默认无认证、绑全部接口，CSRF 不构成防护

**位置**：`config.go:33-48`（默认 `HTTP: ":8080"`、`WebToken: ""`）、`websec.go:86-131`、`web.go:19-31`。

`web_token` 为空时 `requireAuth` 直接放行；`GET /` 即可拿到渲染在页面中的 CSRF token（`web.go:138`），随后任意 LAN 客户端可 `POST /approve|/reject|/blacklist|/refresh|/api/entity|/api/device|/api/import`，或 `GET /api/devices|/api/export` 枚举 topic、序列号等。CSRF 只防跨站请求伪造，**不防能直接访问服务的未认证攻击者**。Docker 示例 `-p 8080:8080` 还会把该接口暴露到宿主机网络。

**修复**：默认绑定 `127.0.0.1:8080`；非回环绑定且 `web_token` 为空时拒绝启动（或至少高声告警）；文档与示例改为先设强随机 token。长期应引入会话登录而非仅 Bearer。

## 3. 【高】配置加载失败时 fail-open 回退默认值

**位置**：`main.go:17-21`。

```go
cfg, err := LoadConfig(*configPath)
if err != nil { log.Printf(...); cfg = DefaultConfig() } // auto + # + :8080 + 无 token
```

配置文件缺失、YAML 语法错误、非法 `mode` 都会静默变成最危险的默认配置。`LoadConfig`（`config.go:51-67`）还未用 `KnownFields`，拼错 `web_tokne` 会被静默忽略，运维误以为已启用认证；`backend` 任意非 `yaml` 值都按 SQLite 处理，`discovery_prefix`、`keep_alive`、`http` 均无格式校验。

**修复**：`LoadConfig` 出错即 `log.Fatalf`（fail-closed），如需兼容需显式 `--allow-defaults`；启用严格解码并校验 `backend ∈ {sqlite,yaml}`、`discovery_prefix` 不含通配符/控制字符、`keep_alive > 0`、`web_token` 长度下限。

## 4. 【高】MQTT 信任边界：`auto` + `#` + 任意发布者可伪造/污染设备

**位置**：`mqtt.go:80-87,163-276`，`infer.go:37-56`。

默认订阅 `#`、默认 `mode: auto`、观察 3 条消息即发布 retained discovery。任何能发布 JSON 的 MQTT 客户端都能：

- 凭空创建 HA 设备，`tags.model/manufacturer/serial/ups_name`（`infer.go:38-52`，**无长度上限**）任意伪造；
- 对**已批准**设备持续覆盖 `Name/Model/Serial`（`applyInferred` + `UpsertDevice`）与实体集合（`ReplaceEntitiesWithChange`），下次重发布即生效；
- 以每 topic 3 条消息为代价批量刷设备/实体，retained 消息长期驻留 broker。

黑名单是**拒绝名单**，默认放行一切，无法替代 broker ACL。

**修复**：默认 `mode: approval`、默认收窄 `subscribe`；文档强制要求 broker ACL：mqtt2ha 专用账号仅可订阅目标 topic、可发布 `homeassistant/#`，普通设备账号不可发布 `homeassistant/#`；已批准设备不再接受 MQTT 侧元数据/实体覆盖（仅 `pending` 可推断）；对字段数、设备总数、单 topic 速率设上限。

## 5. 【中高】伪造自发现消息可永久拉黑合法设备

**位置**：`mqtt.go:104-160`（`onSelfDiscovery`）。

仅凭一条 `homeassistant/+/+/config` 消息中 `{"state_topic": "<受害 topic>"}`，且 `unique_id` 不以 `mqtt2ha_` 开头，即删除 pending 设备并拉黑该 topic。无需校验 component、device identifiers、payload 等完整性；retained 自发现消息在每次重连时重放，`selfDiscIdx` 永不失效，手动解黑名单后重启又会被重新拉黑。

**修复**：校验完整 discovery 结构（component 白名单、非空 `unique_id`、device identifiers、合法 payload 字段）；`selfDiscIdx` 加 TTL/过期清理；依赖 broker ACL 限制 `homeassistant/#` 发布者（见 #4）；拉黑前在 `approval` 模式下仅告警不自动删除。

## 6. 【中】MQTT 仅明文，无 TLS 支持

**位置**：`mqtt.go:51-56`，全仓无 `SetTLSConfig` / `tls://` 处理。

`AddBroker` 收到 `localhost:1883` 即走明文 TCP，用户名/密码与全部数据可被嗅探、中间人篡改。远程 broker 场景下凭据泄露即等于 broker 接管。

**修复**：增加 `tls: {ca_file, cert_file, key_file, insecure_skip_verify}` 配置，支持 `tls://`/`ssl://`；非回环明文连接时告警；默认 `insecure_skip_verify: false`。

## 7. 【中】多处无界输入 / 无超时，DoS 面

**位置**：`mqtt.go:210-237`（`json.Unmarshal(msg.Payload())` 无大小上限）、`infer.go:71-87`（仅字段字符串限 80，tags/字段名/字段数不限）、`main.go:65`（`http.Server` 无 `ReadHeaderTimeout/ReadTimeout/WriteTimeout/IdleTimeout/MaxHeaderBytes`）、`mqtt.go:296,308`（`tok.Wait()` 无超时）、`websec.go:29` / `mqtt.go:35`（`authFails`、`selfDiscIdx` 仅在访问时惰性过期，无周期清理）。

**理由**：单个超大/深嵌套 payload、数千字段、数万 topic 即可耗尽内存与 HA discovery 发布；慢速 HTTP 连接可占满连接；broker 卡住时 `publishDevice` 永久阻塞回调。

**修复**：`onData` 先判 `len(payload) > 64KiB~1MiB` 丢弃；字段数（如 ≤100）、字段名/标签长度上限；设置 HTTP 各超时与 `MaxHeaderBytes`；`Publish(...).WaitTimeout(5s)`；启动后台 goroutine 周期清理 `authFails`/`selfDiscIdx`；对 `onData` 做每 topic 限速。

## 8. 【中】Import multipart 磁盘 DoS + 校验不完整

**位置**：`websec.go:61-62`、`web.go:446-547`。

`ParseMultipartForm(1<<20)` 的参数是**内存**上限，超限部分会落盘为临时文件且**无总量上限**，全仓从未调用 `r.MultipartForm.RemoveAll()`，临时文件泄漏直至进程退出。`handleImport` 先对已消费的 `r.Body` 做 `Decode` 再回退 `FormFile`，逻辑脆弱。校验方面：仅查 topic 非空/唯一、ID、component、status；**未限字符串长度、未禁 topic 中的 `+`/`#`/控制字符、未校验 blacklist 条目（可拉黑 `#`）、`MsgCount` 可为负或天文数字**。`YamlStore.ImportSnapshot`（`yamlstore.go:730-797`）先重置内存映射再写文件，中途失败留下内存/磁盘不一致。

**修复**：在 `ParseMultipartForm` **之前**对 `r.Body` 套 `MaxBytesReader`；处理完调用 `RemoveAll()`；导入校验 topic 正则 `^[^+#\s]+(/[^+#\s]+)*$`、各字符串长度上限、blacklist 禁通配符、`MsgCount >= 0`；YAML 导入改为先写临时文件全部成功后再切换/删除旧文件。

## 9. 【中】YAML 后端文件名碰撞 + 加载不校验

**位置**：`yamlstore.go:102-110,148-271,573-626`，`mqtt.go:295,304`。

`sanitizeTopic` 只替换 `/ \ 空格 # + *`，不含哈希后缀：topic `blacklist` 会覆盖 `blacklist.yaml`；`a/b` 与 `a_b` 映射同一文件互相覆盖（README 已承认碰撞，但未修复）。`load()`/`ReloadDevice()` 不校验 `component`/`status`/`field`，而 `BuildDiscovery`/`publishDevice` 直接把 `component` 拼入发布 topic——含 `/` 的 component 可把 retained 空消息发布到任意 topic，删除他人 HA discovery。

**修复**：设备文件名加 `deviceKey` 式哈希后缀并保留 `blacklist.yaml` 名称；`load`/`ReloadDevice`/`BuildDiscovery` 统一校验 component 白名单、status 白名单、field 正则，拒绝含 `/`、通配符的 component。

## 10. 【低-中】认证 / CSRF 加固不足

**位置**：`websec.go:45-82,141-148`。

- 锁定仅按源 IP：8 次失败锁 5 分钟，分布式 IP 可无限试错，无全局限速/指数退避。
- `subtle.ConstantTimeCompare` 在长度不同时立即返回，存在长度时序侧信道（网络下利用难度高）。
- CSRF token 为**进程级全局静态**，不绑定会话/IP/用户，永不轮换；`requireWrite` 还允许 `PUT`。
- CSP 缺 `frame-ancestors`/`X-Frame-Options`，存在点击劫持面。

**修复**：全局 + 按 IP 双层限速与退避；比较前先对双方做 SHA-256 再恒定时间比较；改为按会话的 CSRF（Cookie + token、登录/重启轮换），仅允许 `POST`；补 `frame-ancestors 'none'`。

## 11. 【低】错误信息泄露与未认证导出

**位置**：`web.go:130,135,158,200,230,...` 多处 `http.Error(w, err.Error(), 500)`；`web.go:413-444`。

内部 DB/SQL 错误直接回显客户端；未认证时 `/api/devices`、`/api/export` 泄露全部 topic、序列号、消息计数。

**修复**：客户端只返回通用错误，细节写服务端日志；导出接口在无 token 时至少要求回环来源或强制认证。

## 12. 【低】SQLite `UpdateEntity` 静默丢弃 `component`

**位置**：`store.go:238-242`。

```sql
UPDATE entities SET name=?, device_class=?, unit=?, icon=?, enabled=? WHERE id=?
```

`e.Component` 未写入，与 `YamlStore.UpdateEntity`（`yamlstore.go:439-458`，整条替换）行为不一致：SQLite 后端经 Web 改 component 后重发布仍用旧 component，运维误判。`UpdateDeviceMeta`/`UpdateDeviceStatus` 也不检查 `RowsAffected`。

**修复**：补 `component=?`；检查影响行数，未命中返回 not-found。

## 13. 【低】MQTT ClientID 可预测

**位置**：`mqtt.go:53,343-345`：`ClientID + "_" + (UnixNano()%100000)`。

仅 10 万取值、每 100 微秒重复，攻击者可枚举猜测并以同 ID 连接踢掉真实客户端（session takeover DoS）。

**修复**：用 `crypto/rand` 生成 16 字节以上十六进制后缀。

## 14. 【低】凭据明文 + 文件权限过宽

**位置**：`config.example.yaml`（明文 `password`/`web_token`）、`yamlstore.go:77,314,703`（目录 `0755`、文件 `0644`）、SQLite 无权限控制。

多用户主机上其他本地用户可读 MQTT 密码与 Web token。

**修复**：启动时检查 `config.yaml` 权限并告警（建议 `0600`）；DB/YAML 文件以 `0600` 创建；支持环境变量/secret 文件注入凭据。

## 15. 【低】供应链与发布加固

**位置**：`Dockerfile:4,15`（`golang:1.25-alpine`、`alpine:3.20` 未 pin digest）、`.github/workflows/release.yml`（仅 vet+test，未跑 `govulncheck`）、无 Dependabot。

**修复**：镜像 pin digest；Release 增加 `govulncheck`；启用 Dependabot/Renovate；发布产物加 SBOM 与签名（cosign/SLSA）。

---

## 已核查且未发现问题的方面

- **SQL 注入**：全部查询使用 `?` 占位符，无字符串拼接 SQL。
- **XSS**：首页使用 `html/template`（上下文自动转义），API 使用 `json.Marshal`。
- **SSRF / 任意文件读写**：Web 层无 URL 拉取、无按用户输入拼路径的文件读取；`idFromPath` 解析为整数，黑名单删除为精确字符串匹配。
- **方法与 CSRF 基础防护**：写操作已 POST-only + CSRF（`websec.go:45-82`），`requireAuth` 覆盖全部路由，`clientIPOf` 不信任 `X-Forwarded-For`。
- **CI**：Actions 已 pin SHA，CI 含 gofmt/vet/`-race` 测试与 `govulncheck`；Docker 运行时以非 root 用户运行，`.dockerignore` 已排除 `.git`/`config.yaml`。

## 修复优先级建议

1. **立即**：#1 字段白名单/下标转义、#2 默认回环 + 强制 token、#3 配置失败 fail-closed、#4 默认 `approval` + 收窄订阅并落实 broker ACL。
2. **短期**：#5 自发现校验、#6 TLS、#7 输入上限与 HTTP 超时、#8 multipart 上限与导入校验。
3. **中期**：#9 YAML 文件名/校验、#10 会话化 CSRF 与全局限速、#12-#15 低危与供应链加固。
