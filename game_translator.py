import threading
import queue
import time
import yaml
import logging
import numpy as np
import pyautogui
import cv2
import tkinter as tk
from PIL import Image, ImageTk
import requests
import websocket
import json
import hashlib
import hmac
import base64
import random
from datetime import datetime, timezone
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ---------- 可选依赖导入（缺失时不崩溃）----------
try:
    import keyboard

    KEYBOARD_AVAILABLE = True
except (ImportError, OSError):
    keyboard = None
    KEYBOARD_AVAILABLE = False
    print("警告：keyboard 库不可用（可能需要管理员权限），热键功能将禁用。")

try:
    import soundcard as sc

    SOUNDCARD_AVAILABLE = True
except (ImportError, OSError):
    sc = None
    SOUNDCARD_AVAILABLE = False
    print("警告：soundcard 库不可用，语音翻译功能将禁用。")

# EasyOCR
try:
    import easyocr

    EASYOCR_AVAILABLE = True
except (ImportError, OSError):
    easyocr = None
    EASYOCR_AVAILABLE = False
    print("警告：EasyOCR 库不可用，文字翻译功能将禁用。")

# ================== 全局配置与初始化 ==================
CONFIG_PATH = "config.yaml"
running = threading.Event()
running.set()

# 优先初始化日志，确保所有错误都能被记录
logging.basicConfig(
    filename="game_translator.log",
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    encoding="utf-8"
)


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)
            if not isinstance(config, dict):
                raise yaml.YAMLError("配置文件必须是字典格式")
            return config
    except FileNotFoundError:
        logging.critical(f"配置文件 {CONFIG_PATH} 不存在，请创建并填写密钥")
        raise
    except yaml.YAMLError as e:
        logging.critical(f"配置文件格式错误: {e}")
        raise
    except Exception as e:
        logging.critical(f"加载配置文件失败: {e}")
        raise


def save_config(new_config):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.dump(new_config, f, allow_unicode=True, sort_keys=False)
        logging.info("配置已保存")
        return True
    except Exception as e:
        logging.error(f"保存配置失败: {e}")
        return False


config = load_config()

# ---------- 从环境变量覆盖 API 密钥（保护敏感信息）----------
def _apply_env_overrides(cfg):
    """用环境变量覆盖配置中的 API 密钥，优先级高于 config.yaml"""
    import os
    env_map = {
        ("asr", "api_key"):    "XFYUN_ASR_API_KEY",
        ("asr", "api_secret"): "XFYUN_ASR_API_SECRET",
        ("asr", "appid"):      "XFYUN_ASR_APPID",
        ("translate", "appid"):  "BAIDU_TRANSLATE_APPID",
        ("translate", "secret"): "BAIDU_TRANSLATE_SECRET",
        ("translate", "api_key"): "BAIDU_TRANSLATE_KEY",
        ("translate", "deepl_key"): "DEEPL_API_KEY",
    }
    for (section, key), env_var in env_map.items():
        val = os.getenv(env_var)
        if val:
            cfg.setdefault(section, {})[key] = val
            logging.info(f"已从环境变量 {env_var} 加载 {section}.{key}")

_apply_env_overrides(config)

try:
    from dotenv import load_dotenv, find_dotenv
    load_dotenv(find_dotenv())
    _apply_env_overrides(config)
except ImportError:
    pass


# 多语言 UI
LOCALE = {
    "zh": {"waiting": "等待翻译...", "original": "原文", "translated": "译文",
           "asr_off": "语音翻译已关闭", "ocr_off": "文字翻译已关闭",
           "asr_on": "语音翻译已开启", "ocr_on": "文字翻译已开启",
           "select_region": "按F3框选OCR区域（按Esc取消）", "region_saved": "OCR区域已保存",
           "hotkey_fail": "热键注册失败，请检查权限", "asr_unavailable": "语音识别不可用"},
    "en": {"waiting": "Waiting...", "original": "Original", "translated": "Translation",
           "asr_off": "ASR Off", "ocr_off": "OCR Off",
           "asr_on": "ASR On", "ocr_on": "OCR On",
           "select_region": "Press F3 to select OCR region (Esc to cancel)", "region_saved": "OCR region saved",
           "hotkey_fail": "Hotkey registration failed, check permissions", "asr_unavailable": "ASR unavailable"},
    "ja": {"waiting": "翻訳待機中...", "original": "原文", "translated": "翻訳",
           "asr_off": "音声翻訳オフ", "ocr_off": "文字翻訳オフ",
           "asr_on": "音声翻訳オン", "ocr_on": "文字翻訳オン",
           "select_region": "F3でOCR領域を選択（Escでキャンセル）", "region_saved": "OCR領域を保存しました",
           "hotkey_fail": "ホットキー登録失敗、権限を確認してください", "asr_unavailable": "音声認識不可用"},
    "ko": {"waiting": "번역 대기 중...", "original": "원문", "translated": "번역",
           "asr_off": "음성 번역 꺼짐", "ocr_off": "문자 번역 꺼짐",
           "asr_on": "음성 번역 켜짐", "ocr_on": "문자 번역 켜짐",
           "select_region": "F3을 눌러 OCR 영역 선택 (Esc 취소)", "region_saved": "OCR 영역 저장됨",
           "hotkey_fail": "단축키 등록 실패, 권한을 확인하세요", "asr_unavailable": "음성 인식 불가"}
}

lang = config.get("ui_lang", "zh")
if lang not in LOCALE:
    logging.warning(f"不支持的语言 {lang}，使用默认中文")
    lang = "zh"
L = LOCALE[lang]

# 翻译目标语言映射（小写代码，百度/谷歌使用；DeepL 会在请求中转为大写）
UI_TO_TARGET = {
    "zh": "zh", "en": "en", "ja": "ja", "ko": "ko",
    "fr": "fr", "de": "de", "es": "es", "ru": "ru"
}
TARGET_LANG = UI_TO_TARGET.get(lang, "zh")

# HTTP 会话及重试策略（解决网络波动）
session = requests.Session()
retry_strategy = Retry(
    total=3,
    backoff_factor=1,
    status_forcelist=[429, 500, 502, 503, 504]
)
adapter = HTTPAdapter(max_retries=retry_strategy)
session.mount("https://", adapter)
session.mount("http://", adapter)


# ================== 框选 OCR 区域 ==================
class RegionSelector:
    def __init__(self, overlay):
        self.overlay = overlay
        self.selecting = False
        self.start_x = 0
        self.start_y = 0
        self.rect_id = None
        self.root = None
        self.old_ocr_state = False

    def start_selection(self):
        global ocr_on
        if self.selecting:
            return

        self.selecting = True
        self.old_ocr_state = ocr_on
        ocr_on = False  # 暂停 OCR 防止干扰

        try:
            self.root = tk.Toplevel(self.overlay.root)
            self.root.attributes("-fullscreen", True)
            self.root.attributes("-alpha", 0.3)
            self.root.attributes("-topmost", True)
            self.root.overrideredirect(True)
            self.root.config(bg="black")

            # 绑定关闭事件，防止意外关闭导致状态锁死
            self.root.protocol("WM_DELETE_WINDOW", self.cancel_selection)

            self.canvas = tk.Canvas(self.root, cursor="cross", bg="black", highlightthickness=0)
            self.canvas.pack(fill="both", expand=True)

            self.canvas.bind("<ButtonPress-1>", self.on_press)
            self.canvas.bind("<B1-Motion>", self.on_drag)
            self.canvas.bind("<ButtonRelease-1>", self.on_release)
            self.canvas.bind("<Escape>", self.cancel_selection)
            self.canvas.focus_set()

            self.overlay.update(L["select_region"])
        except Exception as e:
            logging.error(f"创建区域选择窗口失败: {e}")
            self.cancel_selection()

    def on_press(self, event):
        self.start_x = event.x
        self.start_y = event.y
        if self.rect_id:
            self.canvas.delete(self.rect_id)
        self.rect_id = self.canvas.create_rectangle(
            self.start_x, self.start_y, self.start_x, self.start_y,
            outline="red", width=2, fill="red", stipple="gray50"
        )

    def on_drag(self, event):
        if self.rect_id:
            self.canvas.coords(self.rect_id, self.start_x, self.start_y, event.x, event.y)

    def on_release(self, event):
        end_x = event.x
        end_y = event.y

        left = min(self.start_x, end_x)
        top = min(self.start_y, end_y)
        width = abs(end_x - self.start_x)
        height = abs(end_y - self.start_y)

        if width < 50 or height < 20:
            self.cancel_selection()
            return

        config["ocr_region"] = [left, top, width, height]
        save_config(config)

        global ocr_on
        ocr_on = self.old_ocr_state

        self.cleanup()
        self.overlay.update(L["region_saved"])
        logging.info(f"OCR区域已设置为: {config['ocr_region']}")

    def cancel_selection(self, event=None):
        if self.selecting:
            global ocr_on
            ocr_on = self.old_ocr_state
            self.cleanup()
            self.overlay.update(L["waiting"])

    def cleanup(self):
        if self.root:
            try:
                self.root.destroy()
            except Exception as e:
                logging.error(f"销毁区域选择窗口失败: {e}")
            self.root = None
        self.selecting = False
        self.rect_id = None


# ================== 音频采集 ==================
class AudioCapture:
    def __init__(self):
        if not SOUNDCARD_AVAILABLE:
            raise RuntimeError("soundcard 库不可用")

        # 关键修复：获取所有支持系统声音录制的回环设备（include_loopback=True）
        mics = sc.all_microphones(include_loopback=True)
        if not mics:
            raise RuntimeError("未检测到支持系统声音录制的设备，请检查声卡驱动")

        # 保持配置键名兼容，原speaker_index现在对应回环设备索引
        mic_idx = config.get("audio", {}).get("speaker_index", 0)
        if mic_idx >= len(mics):
            logging.warning(f"指定的音频设备索引 {mic_idx} 不存在，使用默认设备")
            mic_idx = 0

        self.mic_device = mics[mic_idx]
        self.samplerate = 16000
        self.mic = None

        # 正确：从麦克风/回环设备创建录音机
        self.mic = self.mic_device.recorder(
            samplerate=self.samplerate,
            channels=1,
            blocksize=1024
        )
        self.mic.__enter__()
        logging.info(f"已连接音频录制设备: {self.mic_device.name}")

    def read(self):
        if not self.mic:
            return None
        try:
            return self.mic.record(numframes=1024)
        except Exception as e:
            logging.error(f"音频读取错误: {e}")
            return None

    def close(self):
        if self.mic:
            try:
                self.mic.__exit__(None, None, None)
                logging.info("音频设备已关闭")
            except Exception as e:
                logging.error(f"关闭音频设备失败: {e}")
            self.mic = None


def is_silent(audio_data):
    if audio_data is None:
        return True
    threshold = config.get("audio", {}).get("silence_threshold", 0.005)
    return np.mean(np.abs(audio_data)) < threshold


class XFASR:
    def __init__(self, callback):
        self.callback = callback
        self.ws = None
        self.reconnect_delay = 3
        self.last_text = ""
        self.last_text_time = 0
        self._first_frame = True

        asr_config = config.get("asr", {})
        if not asr_config.get("api_key") or not asr_config.get("api_secret"):
            raise ValueError("讯飞ASR API密钥未配置")

    def start(self):
        threading.Thread(target=self._connect_loop, daemon=True).start()

    def _connect_loop(self):
        fail_count = 0
        while running.is_set():
            try:
                self._first_frame = True
                url = self._create_url()
                self.ws = websocket.WebSocketApp(
                    url,
                    on_open=self.on_open,
                    on_message=self.on_message,
                    on_error=self.on_error,
                    on_close=self.on_close
                )
                self.ws.run_forever()
                fail_count = 0
            except Exception as e:
                fail_count += 1
                if fail_count > 10:
                    logging.error("ASR 连续失败超过10次，停止重试。请检查 config.yaml 中的讯飞 API 密钥")
                    break
                self.reconnect_delay = min(self.reconnect_delay * 1.5, 30)
                logging.error(f"ASR连接失败（{fail_count}/10），{self.reconnect_delay:.0f}秒后重试: {e}")
            time.sleep(self.reconnect_delay)

    def close(self):
        """主动关闭WebSocket连接，确保线程可退出"""
        if self.ws:
            try:
                self.ws.close()
                logging.info("ASR WebSocket已主动关闭")
            except Exception as e:
                logging.error(f"关闭ASR WebSocket失败: {e}")

    def on_open(self, ws):
        logging.info("讯飞ASR连接成功")
        # 发送握手参数帧（必须包含 appid）
        params = {
            "common": {"app_id": config["asr"]["appid"]},
            "business": {
                "language": "zh_cn",
                "domain": "iat",
                "accent": "mandarin",
                "vad_eos": 3000
            },
            "data": {
                "status": 0,
                "format": "audio/L16;rate=16000",
                "encoding": "raw"
            }
        }
        try:
            ws.send(json.dumps(params))
            self._first_frame = True
        except Exception as e:
            logging.error(f"发送ASR握手参数失败: {e}")

    def send_audio(self, pcm):
        if self.ws and self.ws.sock and self.ws.sock.connected:
            try:
                data = pcm.tobytes()
                base64_audio = base64.b64encode(data).decode()
                self.ws.send(
                    '{"data":{"status":1,"format":"audio/L16;rate=16000","encoding":"raw","audio":"' + base64_audio + '"}}'
                )
            except Exception as e:
                logging.debug(f"发送音频失败: {e}")

    def on_message(self, ws, msg):
        try:
            r = json.loads(msg)
        except json.JSONDecodeError:
            logging.error(f"解析讯飞消息失败: {msg}")
            return

        if r.get("code") != 0:
            logging.error(f"ASR错误: {r.get('message')}")
            return

        try:
            data = r.get("data", {})
            result = data.get("result", {})
            ws_list = result.get("ws", [])

            text = ""
            for ws_item in ws_list:
                cw_list = ws_item.get("cw", [])
                for cw_item in cw_list:
                    text += cw_item.get("w", "")

            current_time = time.time()
            if text and (text != self.last_text or current_time - self.last_text_time > 1.5):
                self.callback(text)
                self.last_text = text
                self.last_text_time = current_time
        except Exception as e:
            logging.error(f"提取识别文本失败: {e}")

    def on_error(self, ws, error):
        logging.error(f"WebSocket错误: {error}")

    def on_close(self, ws, close_status_code, close_msg):
        logging.info(f"ASR连接关闭，状态码: {close_status_code}")

    def _create_url(self):
        now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
        host = "iat-api.xfyun.cn"
        path = "/v2/iat"

        signature_origin = f"host: {host}\ndate: {now}\nGET {path} HTTP/1.1"
        signature = hmac.new(
            config["asr"]["api_secret"].encode(),
            signature_origin.encode(),
            hashlib.sha256
        ).digest()
        signature_b64 = base64.b64encode(signature).decode()

        auth_param = (
            f'api_key="{config["asr"]["api_key"]}", '
            f'algorithm="hmac-sha256", '
            f'headers="host date request-line", '
            f'signature="{signature_b64}"'
        )
        auth_b64 = base64.b64encode(auth_param.encode()).decode()

        return f"wss://{host}{path}?authorization={auth_b64}&date={now}&host={host}"


# ================== 多翻译引擎支持（已修复所有报错）==================
last_translate_time = 0
translate_lock = threading.Lock()


def translate_baidu(text):
    """百度翻译API（修复52003错误，明确密钥字段）"""
    translate_config = config.get("translate", {})
    appid = translate_config.get("appid", "").strip()
    secret_key = translate_config.get("secret", translate_config.get("api_key", "")).strip()

    if not appid or not secret_key:
        logging.error("百度翻译需要 appid 和 secret，请在 config.yaml 中正确填写")
        return "[翻译失败：未配置百度翻译密钥]"

    salt = str(random.randint(32768, 65536))
    sign_str = f"{appid}{text.strip()}{salt}{secret_key}"
    sign = hashlib.md5(sign_str.encode("utf-8")).hexdigest()

    try:
        r = session.post(
            "https://fanyi-api.baidu.com/api/trans/vip/translate",
            data={
                "q": text.strip(),
                "from": translate_config.get("source_lang", "auto"),
                "to": TARGET_LANG,
                "appid": appid,
                "salt": salt,
                "sign": sign
            },
            timeout=15
        )
        r.raise_for_status()
        data = r.json()

        if "error_code" in data:
            error_msg = data["error_msg"]
            error_code = data["error_code"]
            logging.error(f"百度翻译错误 [{error_code}]: {error_msg}")

            # 常见错误码中文提示
            error_hints = {
                "52003": "用户未授权，请检查appid和secret是否正确，且已开通通用翻译API",
                "54001": "签名错误，请检查secret是否正确",
                "54003": "访问频率受限，请降低请求频率",
                "54004": "账户余额不足，请充值",
                "58001": "不支持的目标语言"
            }
            hint = error_hints.get(error_code, error_msg)
            return f"[翻译失败: {hint}]"

        return "".join(item["dst"] for item in data.get("trans_result", []))
    except Exception as e:
        logging.error(f"百度翻译请求失败: {str(e)}")
        return "[翻译失败：网络错误或服务不可用]"


def translate_deepl(text):
    """DeepL翻译API（修复代理配置和错误提示）"""
    translate_config = config.get("translate", {})
    api_key = translate_config.get("api_key", "").strip()

    if not api_key:
        logging.error("DeepL API密钥未配置")
        return "[翻译失败：未配置DeepL密钥]"

    # 验证免费版密钥格式
    if not api_key.startswith("fx:"):
        logging.warning("DeepL免费版密钥必须以'fx:'开头，请检查")

    try:
        proxies = translate_config.get("proxies")
        r = session.post(
            "https://api-free.deepl.com/v2/translate",
            data={
                "auth_key": api_key,
                "text": text.strip(),
                "target_lang": TARGET_LANG.upper(),
                "source_lang": translate_config.get("source_lang", "auto").upper()
            },
            timeout=15,
            proxies=proxies
        )
        r.raise_for_status()
        data = r.json()

        translations = data.get("translations", [])
        if not translations:
            return "[翻译失败：无结果]"

        return translations[0].get("text", "[翻译失败：结果为空]")
    except requests.exceptions.HTTPError as e:
        status_code = e.response.status_code
        if status_code == 403:
            return "[翻译失败：DeepL密钥无效或已过期]"
        elif status_code == 429:
            return "[翻译失败：请求太频繁，请稍后再试]"
        elif status_code == 456:
            return "[翻译失败：免费额度已用尽]"
        else:
            logging.error(f"DeepL HTTP错误 {status_code}: {e}")
            return f"[翻译失败：HTTP错误 {status_code}]"
    except requests.exceptions.ProxyError:
        return "[翻译失败：代理连接失败，请检查代理设置]"
    except Exception as e:
        logging.error(f"DeepL翻译失败: {str(e)}")
        return "[翻译失败：网络错误或服务不可用]"


def translate_google(text):
    """谷歌翻译（修复代理配置和响应解析）"""
    try:
        proxies = config.get("translate", {}).get("proxies")
        r = session.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": config.get("translate", {}).get("source_lang", "auto"),
                "tl": TARGET_LANG,
                "dt": "t",
                "q": text.strip()
            },
            timeout=15,
            proxies=proxies
        )
        r.raise_for_status()
        data = r.json()

        # 增强响应解析健壮性
        if isinstance(data, list) and len(data) > 0:
            result = []
            for item in data[0]:
                if isinstance(item, list) and len(item) > 0 and item[0]:
                    result.append(item[0])
            return "".join(result)
        else:
            logging.error(f"谷歌翻译响应格式异常: {data}")
            return "[翻译失败：响应格式异常]"
    except requests.exceptions.ProxyError:
        return "[翻译失败：代理连接失败，请检查代理设置]"
    except requests.exceptions.ConnectionError:
        return "[翻译失败：无法连接谷歌翻译，请检查网络或代理]"
    except Exception as e:
        logging.error(f"谷歌翻译失败: {str(e)}")
        return "[翻译失败：网络错误或服务不可用]"


def translate(text):
    """统一翻译入口（增加引擎自动降级）"""
    global last_translate_time
    if not text or not text.strip():
        return ""

    # 限流保护
    with translate_lock:
        current_time = time.time()
        if current_time - last_translate_time < 0.3:  # 增加间隔避免触发限制
            time.sleep(0.3 - (current_time - last_translate_time))
        last_translate_time = time.time()

    provider = config.get("translate", {}).get("provider", "baidu").lower()
    result = None

    # 主引擎尝试
    if provider == "baidu":
        result = translate_baidu(text)
    elif provider == "deepl":
        result = translate_deepl(text)
    elif provider == "google":
        result = translate_google(text)
    else:
        logging.warning(f"不支持的翻译提供商 {provider}，使用百度翻译")
        result = translate_baidu(text)

    # 自动降级：如果主引擎失败，尝试备用引擎
    if result and result.startswith("[翻译失败") and provider != "baidu":
        logging.info(f"{provider}翻译失败，自动降级到百度翻译")
        result = translate_baidu(text)

    return result



# ================== OCR（EasyOCR）==================
ENABLE_PREPROCESS = config.get("ocr", {}).get("preprocess", False)


def preprocess_image(img):
    """游戏文字专用预处理：增强对比度，去除背景干扰"""
    if img is None:
        return None
    try:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        enhanced = clahe.apply(gray)
        if ENABLE_PREPROCESS:
            _, binary = cv2.threshold(enhanced, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            return binary
        else:
            return enhanced
    except Exception as e:
        logging.error(f"图像预处理失败: {e}")
        return None


reader = None
if EASYOCR_AVAILABLE:
    # 修复 SSL 下载问题（国内网络环境）
    import ssl
    ssl._create_default_https_context = ssl._create_unverified_context

    ocr_model_path = config.get("ocr", {}).get("model_path", None)
    ocr_langs = config.get("ocr", {}).get("langs", config.get("ocr_langs", ["en"]))
    # EasyOCR 语言代码映射
    easyocr_lang_map = {
        "en": "en", "ja": "ja", "ko": "ko",
        "zh": "ch_sim", "ch_sim": "ch_sim", "ch_tra": "ch_tra",
        "fr": "fr", "de": "de", "es": "es", "ru": "ru"
    }
    easyocr_langs = []
    for lang in ocr_langs:
        mapped = easyocr_lang_map.get(lang, lang)
        if mapped not in easyocr_langs:
            easyocr_langs.append(mapped)
    # ch_sim/ch_tra 只能与 en 搭配
    has_chinese = any(lang in ("ch_sim", "ch_tra") for lang in easyocr_langs)
    if has_chinese:
        easyocr_langs = [lang for lang in easyocr_langs if lang in ("en", "ch_sim", "ch_tra")]
        if "en" not in easyocr_langs:
            easyocr_langs.insert(0, "en")
        logging.info(f"Chinese OCR 仅兼容 en，已过滤语言列表: {easyocr_langs}")

    # 带重试的模型初始化
    max_retries = 3
    for attempt in range(max_retries):
        try:
            reader = easyocr.Reader(
                easyocr_langs,
                gpu=config.get("ocr", {}).get("use_gpu", False),
                model_storage_directory=ocr_model_path,
                download_enabled=True
            )
            logging.info(f"EasyOCR 初始化成功（第{attempt+1}次尝试），支持语言: {ocr_langs} -> {easyocr_langs}")
            break
        except Exception as e:
            logging.warning(f"EasyOCR 初始化失败（第{attempt+1}/{max_retries}次）: {e}")
            if attempt == max_retries - 1:
                # 最终失败：如果是中文模型导致的，回退到纯英文
                if has_chinese and easyocr_langs != ["en"]:
                    logging.info("中文模型下载失败，回退到纯英文 OCR")
                    try:
                        reader = easyocr.Reader(
                            ["en"],
                            gpu=config.get("ocr", {}).get("use_gpu", False),
                            model_storage_directory=ocr_model_path,
                            download_enabled=True
                        )
                        logging.info("EasyOCR 英文模型初始化成功")
                    except Exception as e2:
                        logging.error(f"EasyOCR 英文回退也失败: {e2}")
                        reader = None
                else:
                    reader = None
            else:
                time.sleep(3)  # 重试前等待
else:
    logging.error("EasyOCR库未安装，文字翻译功能不可用")


def capture_chat_text():
    """捕获指定区域的游戏文字并识别"""
    if not reader:
        return None

    region = config.get("ocr_region", [100, 800, 600, 150])
    if len(region) != 4:
        logging.error(f"无效的OCR区域格式: {region}")
        return None

    left, top, w, h = region
    screen_w, screen_h = pyautogui.size()

    if left < 0 or top < 0 or left + w > screen_w or top + h > screen_h:
        logging.warning(f"截图区域超出屏幕范围: {region}")
        return None

    try:
        img = pyautogui.screenshot(region=region)
        img = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        img = preprocess_image(img)
        if img is None:
            return None
        res = reader.readtext(
            img,
            detail=0,
            paragraph=True,
            min_size=10,
            text_threshold=0.7
        )
        text = " ".join(res).strip()
        return text if text else None
    except Exception as e:
        logging.error(f"OCR截图失败: {e}")
        return None

# ================== 悬浮窗 UI ==================
class Overlay:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Game Translator")

        window_size = config.get("ui", {}).get("window_size", "520x220+60+60")
        try:
            self.root.geometry(window_size)
        except tk.TclError:
            self.root.geometry("520x220+60+60")

        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", config.get("ui", {}).get("opacity", 0.88))
        self.root.overrideredirect(True)

        # 主容器
        self.frame = tk.Frame(self.root, bg="#0d1117", bd=1, relief="solid", highlightbackground="#30363d")
        self.frame.pack(fill="both", expand=True)

        # 标题栏
        self.title_bar = tk.Frame(self.frame, bg="#161b22", height=28)
        self.title_bar.pack(fill="x")
        self.title_bar.pack_propagate(False)

        title_label = tk.Label(
            self.title_bar,
            text="  Game Translator",
            font=("微软雅黑", 9),
            bg="#161b22", fg="#8b949e",
            anchor="w"
        )
        title_label.pack(side="left", fill="y")

        close_btn = tk.Label(
            self.title_bar,
            text="✕",
            font=("微软雅黑", 11),
            bg="#161b22", fg="#8b949e",
            padx=10, cursor="hand2"
        )
        close_btn.pack(side="right", fill="y")
        close_btn.bind("<Button-1>", lambda e: self.quit())
        close_btn.bind("<Enter>", lambda e: close_btn.configure(fg="#f85149"))
        close_btn.bind("<Leave>", lambda e: close_btn.configure(fg="#8b949e"))

        # 拖动：标题栏
        self.title_bar.bind("<Button-1>", self.start_drag)
        self.title_bar.bind("<B1-Motion>", self.do_drag)
        title_label.bind("<Button-1>", self.start_drag)
        title_label.bind("<B1-Motion>", self.do_drag)
        self._drag_x = 0
        self._drag_y = 0

        # 右键菜单
        self.menu = tk.Menu(self.root, tearoff=0, bg="#161b22", fg="#c9d1d9",
                            activebackground="#1f6feb", activeforeground="#ffffff")
        self.menu.add_command(label="退出", command=self.quit)
        self.frame.bind("<Button-3>", lambda e: self.menu.post(e.x_root, e.y_root))

        # 文本区（带滚动条）
        text_container = tk.Frame(self.frame, bg="#0d1117")
        text_container.pack(fill="both", expand=True, padx=6, pady=(4, 6))

        self.text_widget = tk.Text(
            text_container,
            font=(config.get("ui", {}).get("font_family", "微软雅黑"),
                  config.get("ui", {}).get("font_size", 11)),
            bg="#0d1117", fg="#c9d1d9",
            wrap="word", borderwidth=0,
            padx=10, pady=8,
            state="disabled",
            cursor="arrow",
            spacing1=2, spacing2=1, spacing3=4
        )
        scrollbar = tk.Scrollbar(text_container, command=self.text_widget.yview, bg="#21262d")
        self.text_widget.configure(yscrollcommand=scrollbar.set)
        self.text_widget.pack(side="left", fill="both", expand=True)
        # 滚动条按需显示
        scrollbar.pack(side="right", fill="y")

        # 文本样式标签
        self.text_widget.tag_configure("status", font=("微软雅黑", 10), foreground="#8b949e",
                                       justify="center", lmargin1=20, lmargin2=20)
        self.text_widget.tag_configure("label_orig", font=("微软雅黑", 9, "bold"), foreground="#58a6ff",
                                       spacing3=2)
        self.text_widget.tag_configure("text_orig", font=("微软雅黑", 10), foreground="#8b949e",
                                       lmargin1=12, lmargin2=12, spacing1=1)
        self.text_widget.tag_configure("label_trans", font=("微软雅黑", 9, "bold"), foreground="#3fb950",
                                       spacing3=6, spacing1=4)
        self.text_widget.tag_configure("text_trans", font=("微软雅黑", 11), foreground="#e6edf3",
                                       lmargin1=12, lmargin2=12, spacing1=2)

        self.update_queue = queue.Queue(maxsize=10)
        self.poll_queue()
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        self._render_status(L["waiting"])

    def _render_status(self, msg):
        self.text_widget.configure(state="normal")
        self.text_widget.delete("1.0", "end")
        self.text_widget.insert("end", msg, "status")
        self.text_widget.configure(state="disabled")

    def _render_translation(self, text):
        """解析 '原文:\n...\n\n译文:\n...' 格式，分色渲染"""
        self.text_widget.configure(state="normal")
        self.text_widget.delete("1.0", "end")

        lines = text.split("\n")
        i = 0
        while i < len(lines):
            line = lines[i]
            if line == L["original"] + ":":
                self.text_widget.insert("end", "\u25b6 " + line + "\n", "label_orig")
                i += 1
                while i < len(lines) and lines[i] != (L["translated"] + ":"):
                    self.text_widget.insert("end", lines[i] + "\n", "text_orig")
                    i += 1
            elif line == L["translated"] + ":":
                self.text_widget.insert("end", "\u25b6 " + line + "\n", "label_trans")
                i += 1
                while i < len(lines):
                    self.text_widget.insert("end", lines[i] + "\n", "text_trans")
                    i += 1
            else:
                i += 1

        self.text_widget.configure(state="disabled")
        self.text_widget.see("end")

    def start_drag(self, event):
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def do_drag(self, event):
        x = event.x_root - self._drag_x
        y = event.y_root - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    def poll_queue(self):
        try:
            while not self.update_queue.empty():
                text = self.update_queue.get_nowait()
                safe_text = text.replace('\0', '').replace('\r', '')
                if L["waiting"] in safe_text and "\n" not in safe_text:
                    self._render_status(safe_text)
                elif L["original"] in safe_text:
                    self._render_translation(safe_text)
                else:
                    self._render_status(safe_text)
        except queue.Empty:
            pass
        except Exception as e:
            logging.error(f"更新UI失败: {e}")
        self.root.after(100, self.poll_queue)

    def update(self, text):
        try:
            if self.update_queue.full():
                try:
                    self.update_queue.get_nowait()
                except queue.Empty:
                    pass
            self.update_queue.put_nowait(text)
        except Exception as e:
            logging.error(f"更新队列操作失败: {e}")

    def quit(self):
        running.clear()
        self.root.destroy()

    def run(self):
        self.root.mainloop()

# ================== 快捷键 ==================
asr_on = True
ocr_on = True


def toggle_asr(overlay):
    global asr_on
    asr_on = not asr_on
    overlay.update(L["asr_on"] if asr_on else L["asr_off"])
    logging.info(f"ASR toggled: {asr_on}")


def toggle_ocr(overlay):
    global ocr_on
    ocr_on = not ocr_on
    overlay.update(L["ocr_on"] if ocr_on else L["ocr_off"])
    logging.info(f"OCR toggled: {ocr_on}")


def register_hotkeys(overlay, region_selector):
    if not KEYBOARD_AVAILABLE:
        overlay.update(L["hotkey_fail"])
        return

    try:
        keyboard.add_hotkey(
            config.get("hotkeys", {}).get("toggle_asr", "f1"),
            toggle_asr, args=(overlay,)
        )
        keyboard.add_hotkey(
            config.get("hotkeys", {}).get("toggle_ocr", "f2"),
            toggle_ocr, args=(overlay,)
        )
        keyboard.add_hotkey(
            config.get("hotkeys", {}).get("select_region", "f3"),
            region_selector.start_selection
        )
        logging.info("热键注册成功")
    except Exception as e:
        logging.error(f"热键注册失败: {e}")
        overlay.update(L["hotkey_fail"])
        print("热键注册失败，请尝试以管理员权限运行。")


# ================== 主线程逻辑 ==================
asr_queue = queue.Queue(maxsize=50)
ocr_queue = queue.Queue(maxsize=50)
threads = []


def on_asr(text):
    if asr_queue.full():
        try:
            asr_queue.get_nowait()
        except queue.Empty:
            pass
    try:
        asr_queue.put_nowait(text)
    except queue.Full:
        pass


def voice_thread():
    audio = None
    asr = None
    try:
        asr = XFASR(on_asr)
        audio = AudioCapture()
        asr.start()
    except Exception as e:
        logging.error(f"语音模块初始化失败: {e}")
        logging.warning("语音模块不可用，ASR功能已禁用")
        return

    while running.is_set():
        try:
            if asr_on:
                chunk = audio.read()
                if chunk is not None and not is_silent(chunk):
                    asr.send_audio(chunk)
        except Exception as e:
            logging.error(f"语音线程异常: {e}")
        time.sleep(0.02)

    # 主动关闭连接以优雅退出
    if asr:
        asr.close()
    if audio:
        audio.close()
    logging.info("语音线程已退出")


def text_thread():
    last_text = ""
    last_text_time = 0

    while running.is_set():
        try:
            if ocr_on:
                t = capture_chat_text()
                current_time = time.time()
                if t and (t != last_text or current_time - last_text_time > 1.0):
                    if ocr_queue.full():
                        try:
                            ocr_queue.get_nowait()
                        except queue.Empty:
                            pass
                    try:
                        ocr_queue.put_nowait(t)
                    except queue.Full:
                        pass
                    last_text = t
                    last_text_time = current_time
        except Exception as e:
            logging.error(f"OCR线程异常: {e}")
        time.sleep(config.get("ocr", {}).get("interval", 0.3))  # EasyOCR 间隔

    logging.info("OCR线程已退出")


def process_thread(overlay):
    while running.is_set():
        try:
            text = None
            try:
                text = asr_queue.get(timeout=0.1)
            except queue.Empty:
                try:
                    text = ocr_queue.get(timeout=0.1)
                except queue.Empty:
                    continue

            if text:
                translated = translate(text)
                if translated:
                    overlay.update(
                        f"{L['original']}:\n{text}\n\n{L['translated']}:\n{translated}"
                    )
        except Exception as e:
            logging.error(f"处理线程异常: {e}")

    logging.info("处理线程已退出")


# ================== 程序入口 ==================
if __name__ == "__main__":
    try:
        overlay = Overlay()
        region_selector = RegionSelector(overlay)
        register_hotkeys(overlay, region_selector)

        # 启动工作线程（非守护线程，确保能正常退出）
        voice_t = threading.Thread(target=voice_thread, daemon=False)
        text_t = threading.Thread(target=text_thread, daemon=False)
        process_t = threading.Thread(target=process_thread, args=(overlay,), daemon=False)

        threads.extend([voice_t, text_t, process_t])

        voice_t.start()
        text_t.start()
        process_t.start()

        logging.info("游戏翻译工具已启动")
        if KEYBOARD_AVAILABLE:
            logging.info("快捷键: F1-语音开关 F2-文字开关 F3-框选OCR区域")
        logging.info("右键悬浮窗可退出程序")

        overlay.run()

        # 等待所有工作线程正常结束
        logging.info("正在等待工作线程退出...")
        for t in threads:
            if t.is_alive():
                t.join(timeout=2.0)

        # 清理键盘钩子
        if KEYBOARD_AVAILABLE:
            try:
                keyboard.unhook_all()
                logging.info("键盘钩子已清理")
            except Exception as e:
                logging.error(f"清理键盘钩子失败: {e}")

        time.sleep(0.5)
        logging.info("程序已正常退出")

    except Exception as e:
        logging.critical(f"程序发生致命错误: {e}", exc_info=True)
        print(f"程序发生致命错误: {e}")
        print("请查看 game_translator.log 获取详细信息")
        exit(1)
