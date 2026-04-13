# main.py 主逻辑：包括字段拼接、模拟请求
# 改进版：加入主动定时cookie续期 + 响应头set-cookie捕获
import re
import json
import time
import random
import logging
import hashlib
import requests
import urllib.parse
import sys
from push import push
from config import data, headers, cookies, READ_NUM, PUSH_METHOD, book, chapter

# 配置日志格式
logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)-8s - %(message)s')

# 加密盐及其它默认值
KEY = "3c5c8717f3daf09iop3423zafeqoi"
COOKIE_DATA = {"rq": "%2Fweb%2Fbook%2Fread", "ql": True}
READ_URL = "https://weread.qq.com/web/book/read"
RENEW_URL = "https://weread.qq.com/web/login/renewal"
FIX_SYNCKEY_URL = "https://weread.qq.com/web/book/chapterInfos"

# 连续失败次数上限，超过则退出（防止cookie过期后无限重试卡死）
MAX_CONSECUTIVE_FAILURES = 10

# ========== 新增：Cookie续期相关配置 ==========
# 每隔多少秒主动刷新一次cookie（建议40-50分钟，远小于90分钟有效期）
COOKIE_REFRESH_INTERVAL = 2400  # 40分钟
# 记录上次cookie刷新时间
last_cookie_refresh_time = int(time.time())
# =============================================


def encode_data(data):
    """数据编码"""
    return '&'.join(f"{k}={urllib.parse.quote(str(data[k]), safe='')}" for k in sorted(data.keys()))


def cal_hash(input_string):
    """计算哈希值"""
    _7032f5 = 0x15051505
    _cc1055 = _7032f5
    length = len(input_string)
    _19094e = length - 1

    while _19094e > 0:
        _7032f5 = 0x7fffffff & (_7032f5 ^ ord(input_string[_19094e]) << (length - _19094e) % 30)
        _cc1055 = 0x7fffffff & (_cc1055 ^ ord(input_string[_19094e - 1]) << _19094e % 30)
        _19094e -= 2

    return hex(_7032f5 + _cc1055)[2:].lower()


def get_wr_skey():
    """刷新cookie密钥"""
    response = requests.post(RENEW_URL, headers=headers, cookies=cookies,
                             data=json.dumps(COOKIE_DATA, separators=(',', ':')))
    for cookie in response.headers.get('Set-Cookie', '').split(';'):
        if "wr_skey" in cookie:
            return cookie.split('=')[-1][:8]
    return None


def extract_cookies_from_response(response):
    """从响应头的Set-Cookie中提取并更新cookies（补充续期手段）"""
    set_cookie_header = response.headers.get('Set-Cookie', '')
    if not set_cookie_header:
        return False

    updated = False
    # 处理可能存在多个Set-Cookie的情况
    # requests库会将多个Set-Cookie合并，用逗号分隔
    for part in set_cookie_header.split(','):
        for segment in part.split(';'):
            segment = segment.strip()
            if '=' in segment:
                key, value = segment.split('=', 1)
                key = key.strip()
                value = value.strip()
                # 只更新我们关心的cookie字段
                if key in ('wr_skey', 'wr_vid', 'wr_rt'):
                    if cookies.get(key) != value:
                        cookies[key] = value
                        logging.info(f"  🔄 从响应头更新cookie: {key}={value[:8]}...")
                        updated = True
    return updated


def fix_no_synckey():
    requests.post(FIX_SYNCKEY_URL, headers=headers, cookies=cookies,
                             data=json.dumps({"bookIds":["3300060341"]}, separators=(',', ':')))


def refresh_cookie():
    """刷新cookie密钥"""
    global last_cookie_refresh_time
    logging.info(f"🍪 尝试刷新cookie")
    new_skey = get_wr_skey()
    if new_skey:
        cookies['wr_skey'] = new_skey
        last_cookie_refresh_time = int(time.time())
        logging.info(f"✅ 密钥刷新成功，新密钥：{new_skey}")
        return True
    else:
        logging.warning("⚠️  无法获取新密钥，使用原有 Cookie")
        return False


def proactive_refresh_if_needed():
    """主动检查是否需要刷新cookie（在cookie过期前刷新）"""
    global last_cookie_refresh_time
    elapsed = int(time.time()) - last_cookie_refresh_time
    if elapsed >= COOKIE_REFRESH_INTERVAL:
        logging.info(f"⏰ 距上次刷新已过{elapsed}秒，主动刷新cookie...")
        return refresh_cookie()
    return True  # 不需要刷新，返回True表示状态正常


# 尝试刷新cookie，如果失败则使用原有cookie
if not refresh_cookie():
    logging.info(f"🔐 使用原有 Cookie:")
    logging.info(f"  wr_vid: {cookies.get('wr_vid', '未找到')}")
    logging.info(f"  wr_skey: {cookies.get('wr_skey', '未找到')}")

index = 1
lastTime = int(time.time()) - 30
logging.info(f"⏱️ 一共需要阅读 {READ_NUM} 次...")

success_count = 0
fail_count = 0
consecutive_failures = 0  # 连续失败计数

while index <= READ_NUM:
    # 连续失败过多，退出
    if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
        logging.error(f"💀 连续失败{consecutive_failures}次，Cookie可能已过期，终止运行。请更新WXREAD_CURL_BASH。")
        break

    # ========== 新增：每次循环前主动检查cookie是否需要刷新 ==========
    proactive_refresh_if_needed()
    # ==============================================================

    # 复制数据避免修改原数据
    current_data = data.copy()
    current_data.pop('s', None)

    current_data['b'] = random.choice(book)
    current_data['c'] = random.choice(chapter)
    thisTime = int(time.time())
    current_data['ct'] = thisTime
    current_data['rt'] = thisTime - lastTime
    current_data['ts'] = int(thisTime * 1000) + random.randint(0, 1000)
    current_data['rn'] = random.randint(0, 1000)
    current_data['sg'] = hashlib.sha256(f"{current_data['ts']}{current_data['rn']}{KEY}".encode()).hexdigest()
    current_data['s'] = cal_hash(encode_data(current_data))

    logging.info(f"⏱️ 尝试第 {index} 次阅读...")

    try:
        response = requests.post(READ_URL, headers=headers, cookies=cookies,
                                 data=json.dumps(current_data, separators=(',', ':')), timeout=10)

        # ========== 新增：每次请求后从响应头捕获set-cookie ==========
        extract_cookies_from_response(response)
        # ===========================================================

        resData = response.json()

        if 'succ' in resData:
            if 'synckey' in resData:
                lastTime = thisTime
                index += 1
                success_count += 1
                consecutive_failures = 0  # 成功则重置连续失败计数
                time.sleep(30)
                logging.info(f"✅ 阅读成功，阅读进度：{(index - 1) * 0.5} 分钟")
            else:
                logging.warning("❌ 无synckey, 尝试修复...")
                fix_no_synckey()
                fail_count += 1
                consecutive_failures += 1
                time.sleep(5)
        else:
            logging.warning(f"❌ 响应异常: {resData}")
            # 尝试刷新cookie
            if refresh_cookie():
                logging.info("🔄 Cookie已刷新，重试本次阅读")
                consecutive_failures = 0
            else:
                fail_count += 1
                consecutive_failures += 1
                time.sleep(5)

    except Exception as e:
        logging.error(f"❌ 请求失败: {e}")
        fail_count += 1
        consecutive_failures += 1
        time.sleep(5)

logging.info(f"🎉 阅读脚本已完成！成功: {success_count}, 失败: {fail_count}")

# 推送结果（无论成功失败都推送，方便知道运行状态）
if PUSH_METHOD not in (None, ''):
    logging.info("⏱️ 开始推送...")
    if success_count > 0:
        push(f"🎉 微信读书自动阅读完成！\n⏱️ 阅读时长：{success_count * 0.5}分钟。\n📊 成功: {success_count}次, 失败: {fail_count}次", PUSH_METHOD)
    elif consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
        push(f"❌ 微信读书刷时长失败！\n💀 连续失败{consecutive_failures}次，Cookie可能已过期。\n请重新抓取curl_bash并更新WXREAD_CURL_BASH。", PUSH_METHOD)

# 如果连续失败导致退出，返回非零退出码
if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
    sys.exit(1)
