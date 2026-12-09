# 本机离线转写（只听 127.0.0.1）

给鲸鱼娘语音上行用的 sidecar。插件把拼好的裸 Opus 发到 `http://127.0.0.1:18790/transcribe`，这里封装成 Ogg Opus、用 ffmpeg 解成 16 kHz WAV，再交给 sherpa-onnx SenseVoice int8。

- 不新开公网端口，不绑定 `0.0.0.0`。
- 日志只写 id、帧数、耗时和文本字节数，不写音频。
- systemd 单元：`aipassport-asr.service`，用户 `ubuntu`。
