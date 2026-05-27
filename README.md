# 🎮 Game Translator — 游戏实时翻译工具

一款基于 OCR 和语音识别的游戏实时翻译悬浮窗，支持在游戏画面上叠加显示翻译结果。

## ✨ 功能

- **OCR 文字翻译**：框选游戏画面区域，自动识别文字并翻译（基于 EasyOCR）
- **ASR 语音翻译**：采集系统音频，实时语音识别并翻译（基于讯飞 iAT）
- **多引擎翻译**：支持百度翻译 / DeepL / 谷歌翻译，自动降级
- **悬浮窗显示**：半透明暗色主题悬浮窗，原文/译文分色渲染，支持滚动
- **热键控制**：F1 语音开关 · F2 文字开关 · F3 框选 OCR 区域
- **多语言**：界面支持中文/英文/日文/韩文

## 📋 环境要求

- Python 3.8+
- Windows 10+（悬浮窗和热键依赖 Windows API）

## 🚀 快速开始

```bash
# 1. 克隆仓库
git clone https://github.com/你的用户名/仓库名.git
cd 仓库名

# 2. 安装依赖
pip install -r requirements.txt

# 3. 配置 API 密钥
cp .env.example .env
# 编辑 .env 填入你的 API 密钥

# 4. 运行
python game_translator.py
```

## 🔑 API 密钥配置

密钥通过 `.env` 文件管理（不会被提交到 Git），编辑 `.env`：

```env
# 讯飞语音识别 - https://console.xfyun.cn/
XFYUN_ASR_API_KEY=你的Key
XFYUN_ASR_API_SECRET=你的Secret
XFYUN_ASR_APPID=你的AppID

# 百度翻译 - https://fanyi-api.baidu.com/
BAIDU_TRANSLATE_APPID=你的AppID
BAIDU_TRANSLATE_SECRET=你的密钥
BAIDU_TRANSLATE_KEY=你的密钥
```

> 只用 OCR 翻译可只配百度翻译；语音识别可选配讯飞

## 🎯 使用方式

| 操作 | 方式 |
|---|---|
| 框选翻译区域 | 按 `F3`，鼠标拖拽框选游戏文字区域 |
| 开关文字翻译 | 按 `F2` |
| 开关语音翻译 | 按 `F1` |
| 移动悬浮窗 | 拖拽标题栏 |
| 退出程序 | 点击标题栏 `✕` 或右键菜单 |

## ⚙️ 配置说明

`config.yaml` 中的非敏感配置：

```yaml
ocr:
  langs: [en, ja, ko, zh]   # 识别语言
  interval: 0.4               # OCR 扫描间隔（秒）

ui:
  window_size: 520x260        # 悬浮窗尺寸
  opacity: 0.88               # 透明度

translate:
  provider: baidu             # 翻译引擎：baidu / deepl / google
```

## 📁 项目结构

```
├── game_translator.py   # 主程序
├── config.yaml          # 非敏感配置
├── .env.example         # 密钥模板
├── .gitignore
└── requirements.txt
```

## ⚠️ 注意事项

- 首次运行会自动下载 EasyOCR 模型（约 30-80MB），中文模型下载失败会自动回退到英文
- 热键功能需要**管理员权限**运行
- 百度翻译每月有免费额度限制
