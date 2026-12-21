# LUMIX S5II/S5IIX Streaming Reference

独立主机端音视频推流参考研究 | Independent host-side audiovisual streaming research.

本项目依据厂商公开规格，通过合成图像、测试音频和本地环回实验，验证标准 H.264 / AAC 与 RTMP(S) 兼容性。它不是松下官方项目，不包含厂商固件或 SDK，不实现机内原生推流功能；示例仅针对本地隔离测试。所有结果均为软件参考测试，而非相机实测。

## 验收结果（2026-12-21）

| 模块 | 证据 |
| --- | --- |
| 公开模式参考 | 14 档 NTSC/PAL 软件编码与解码测试 |
| P0 集成 | 5 个集成场景，4 项无效配置拒绝 |
| P1 RTMP | 单次 1800.23 秒，45,000 / 45,000 视频帧及 84,376 AAC 帧完整解码 |
| P1 RTMPS | 单独 120 秒可信 TLS 会话，3000 视频帧，非可信证书拒绝 |
| P2 云端资源 | 软件路径延迟、受控负载、连续接收与内存采样 |
| P3 独立输入 | YUV/PCM 150 帧、JPEG 320 帧；均为合成素材 |
| 真实设备 | 尚未验收；SDK 公开取景接口可作为后续外部输入的参考 |

完整边界、测试细节和复测方法见 [扩展验收报告](extended-validation.md)；数据见 [基础证据](evidence.json)、[集成测试](test-results.json) 和 [扩展结构化证据](extended-evidence.json)。

## 一键复测

详见 [复现指南](REPRODUCE.md)，含依赖版本、原始输入生成方法和验收标准。使用 `python -m pip install -r requirements.txt` 安装 Python 依赖；运行 `python reproduce.py --suite full --output local-full.json`。`quick` 执行接口、媒体和传输回归；`timing` 执行本地时延与应用层抖动实验；`soak` 独立执行30分钟连续验收。

最新复现证据：[full 套件](reproduce-full.json) · [timing 套件](reproduce-timing.json)。

## 单项复测

依赖 Python 3、Pillow、psutil、FFmpeg/FFprobe（libx264、AAC、RTMP(S)）与 OpenSSL。请在本地测试环境使用合成素材。

- `python stream_reference.py --list-profiles`：列出公开规格参考档位。
- `python integration_test.py`：本地正常会话、受控恢复、停止、有限重试和可信 TLS。
- `python test_jpeg_input.py`：自生成 JPEG 帧与静音的本地接收回归。
- `python soak.py`：在空目录中运行 30 分钟本地环回，可能产生约 1.38 GB 临时文件；请勿提交采集媒体。
- `input_adapter.py`：标准 YUV/PCM 文件型输入参考。

## 公开范围与来源

仅发布独立软件参考、合成测试结果及原创说明，不提供厂家固件、解密分区、设备镜像、SDK 二进制、密钥、私人配置、真实采集素材或原仓库历史。请不要向本仓库提交这些资料。

- [Panasonic S5IIX Streaming manual](https://eww.pavc.panasonic.co.jp/dscoi/DC-S5M2X/html/DC-S5M2X_DVQP2992_eng/0197.html)
- [Panasonic LUMIX SDK](https://av.jpn.support.panasonic.com/support/global/cs/soft/tool/sdk.html)
- [Panasonic S5II HDMI output](https://eww.pavc.panasonic.co.jp/dscoi/DC-S5M2/html/DC-S5M2_DVQP2839_eng/0101.html)

本仓库原创软件和文档采用 [MIT License](LICENSE)。厂商资料及第三方组件仍适用各自许可。
