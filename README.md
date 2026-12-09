# whale-aipassport-vps

「鲸鱼娘」（AI Passport）在 **VPS 侧**的那一半：给设备提供一条 MQTT over TLS 的上行通道，
并在同一台机器上做**离线语音转写**，把设备传来的 Opus 音频变成文字。

设备端、插件端不在这里，本仓库只负责服务端。

## 拓扑

```
设备 ──TLS 8883──▶ stunnel ──127.0.0.1:1883──▶ mosquitto(2.0, ACL)
                                                    │
插件 ──HTTP 127.0.0.1:18790/transcribe──▶ asr_server ──▶ sherpa-onnx(SenseVoice int8)
```

- **1883 永不对外**，只绑 `127.0.0.1`；公网只开 8883，由 stunnel 终结 TLS。
- **18790 也只绑 `127.0.0.1`**，只有本机的插件能调，不新开公网端口。
- 主题约定：`whale/{deviceId}/up`、`/down`、`/presence`。

## 目录

| 路径 | 内容 |
|---|---|
| `mqtt/aipassport.conf` | mosquitto 监听与 ACL 配置，装到 `/etc/mosquitto/conf.d/` |
| `mqtt/aipassport.acl` | 设备账号只能读写自己那棵子树，后端账号只读上行、只写下行 |
| `stunnel/aipassport.conf` | TLS 终结，8883 → 1883 |
| `asr/asr_server.py` | 本机转写 sidecar（标准库 http.server，无第三方 Web 框架） |
| `asr/aipassport-asr.service` | systemd 单元，`MemoryMax=1G`，避免挤掉别的服务 |
| `tools/up-listen.py` | 调试用：订阅并打印某设备的上行报文 |

## 部署

```bash
sudo apt install -y mosquitto stunnel4 ffmpeg python3
./gen-cert.sh 43.163.83.121     # 换成新机的公网 IP 或域名
sudo ./install.sh
```

`install.sh` 只做四件事：装配置、建 MQTT 账号、装 systemd 单元、reload 服务，不改动机器上其他服务。

### 不入库的两样东西

1. **证书私钥**（`/opt/aipassport/certs/server.key`）与客户端凭据——按机器生成，绝不提交。
2. **ASR 的模型与二进制**（约 480 MB）——按需下载：

```bash
# sherpa-onnx 预编译包（含 bin/ 与 lib/）
# https://github.com/k2-fsa/sherpa-onnx/releases
# 模型：sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17
```

放到 `/opt/aipassport/asr/sherpa/{bin,lib}` 与 `/opt/aipassport/asr/models/<模型名>/`，
单元文件里的路径就按这个写。

## 安全边界

- 私钥权限 `600`，只留在本机；对外只发 `.crt`。
- 匿名登录关闭，ACL 按账号分权；设备之间互相看不到对方主题。
- 转写日志只记 id、帧数、耗时和文本字节数，**不落音频、不落正文**。
- `NoNewPrivileges=true`，单元以普通用户运行，不用 root。

## 端口一览

| 端口 | 绑定 | 用途 |
|---|---|---|
| 8883 | 0.0.0.0 | 设备 TLS 接入（唯一公网入口） |
| 1883 | 127.0.0.1 | mosquitto |
| 18790 | 127.0.0.1 | 转写 sidecar |
