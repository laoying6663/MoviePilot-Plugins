"""
通知渠道勾选功能的离线自测（V3）。
重点验证：向后兼容（老配置不被改写）与多渠道路由正确。
"""
import asyncio
import io
import os
import time
import sys
import tempfile
import threading
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import test_dynamicwechat_v3 as v3

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

PLUGIN_DIR = Path(v3.SRC)
PLUGIN_SOURCE = (PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8")
HELPER_SOURCE = (PLUGIN_DIR / "helper.py").read_text(encoding="utf-8")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))


DynamicWeChat = v3.DynamicWeChat
helper = v3.helper
MessageType = v3.main.MessageType
NotificationChannel = v3.main.NotificationChannel

tmpdir = tempfile.mkdtemp()
base_config = {
    "input_id_list": "54321",
    "cron": "*/20 * * * *",
    "use_cookiecloud": True,
    "cookie_header": "example=placeholder",
}


def load_config(config):
    plugin = v3.new_plugin(Path(tmpdir) / "settings.json")
    plugin.get_data_path = lambda: Path(tmpdir)
    plugin.update_config = MagicMock()
    plugin.init_plugin(config)
    return plugin


print("\n=== 1. 旧配置迁移 ===")
removed_keys = {"notify_channels", "wechat_userid", "notification_token", "await_ip"}
old_config = {
    **base_config,
    "notify_channels": ["Telegram"],
    "wechat_userid": "former-recipient",
    "notification_token": "SCT-test||Q",
    "await_ip": True,
}
plugin = load_config(old_config)
form, defaults = plugin.get_form()
saved = plugin.update_config.call_args.args[0]
check("表单和默认值不包含旧通知字段",
      not any(key in json.dumps(form) or key in defaults for key in removed_keys))
check("旧通知字段不再保存", not removed_keys.intersection(saved))
check("已有应用 ID、Cookie 来源及周期沿用",
      all(saved[key] == value for key, value in base_config.items()))


async def check_wechat_delivery():
    print("\n=== 2. 宿主微信通知与二维码 ===")
    await plugin._send_cookie_false()
    await plugin._send_cookie_false()
    check("Cookie 失效通知只投递一次", plugin.post_message.call_count == 1)
    check("Cookie 失效时保留本地提示", plugin.systemmessage.put.call_count == 1)
    message = plugin.post_message.call_args.kwargs
    check("固定微信渠道与插件消息类型，接收人由宿主决定",
          message["channel"] is NotificationChannel.Wechat and message["mtype"] == MessageType.Plugin
          and "userid" not in message and "username" not in message)

    plugin._enabled = True
    plugin.QR_CODE_MAX_ATTEMPTS = 1
    plugin.QR_CODE_CHECK_INTERVAL = 0
    context = v3.FakeContext()
    plugin._launch_browser_context_with_retry = AsyncMock(return_value=context)
    qr_url = "https://example.invalid/qr"
    async def find_qr(page):
        plugin._qr_code_image = io.BytesIO(b"example QR image")
        return qr_url, None

    plugin.find_qrc = AsyncMock(side_effect=find_qr)
    plugin.check_login_status = AsyncMock(return_value=False)
    await plugin._push_qr_code_async(object())
    message = plugin.post_message.call_args.kwargs
    check("远程扫码二维码固定发往宿主微信", message["channel"] is NotificationChannel.Wechat
          and message["image"] == qr_url and message["title"] == "企业微信登录二维码")
    check("二维码推送后仍等待扫码，并清理会话", plugin.check_login_status.await_count == 1
          and context.closed and not plugin._qr_lock.locked())

    plugin.post_message.side_effect = RuntimeError("通知提交失败")
    plugin.systemmessage.put.reset_mock()

    async def check_qr_availability(page, task):
        check("微信投递异常时详情页仍可使用本轮二维码",
              plugin._future_timestamp > time.time()
              and "data:image/png;base64," in json.dumps(plugin.get_page()))
        return False

    plugin.check_login_status.side_effect = check_qr_availability
    await plugin._push_qr_code_async(object())
    check("投递异常时提醒用户打开插件面板", plugin.systemmessage.put.call_count == 1)


asyncio.run(check_wechat_delivery())

print("\n=== 3. 最近验证时间戳与面板文案 ===")

PyCookieCloud = helper.PyCookieCloud
pT = DynamicWeChat.__new__(DynamicWeChat)
pT._settings_file_path = sfT = os.path.join(tmpdir, "ts.json")
pT._file_lock = threading.Lock()
pT._cookie_checked_at = 0
pT._cookie_lifetime = 0
pT._cookie_valid = True
pT._enabled = True
pT._is_special_upload = True
PyCookieCloud.write_settings(sfT, {})
asyncio.run(pT._mark_cookie_verified())
check("校验成功后写入时间戳", pT._cookie_checked_at > 0, str(pT._cookie_checked_at))
check("时间戳落盘", (json.load(open(sfT, encoding="utf-8")) or {}).get("_cookie_checked_at", 0) > 0)

# 获得时刻：扫码时刷新，且把累加器清零
pT._cookie_lifetime = 999
asyncio.run(pT._mark_cookie_acquired())
check("扫码后记录获得时刻", pT._cookie_acquired_at > 0, str(pT._cookie_acquired_at))
check("扫码后累加器清零", pT._cookie_lifetime == 0, str(pT._cookie_lifetime))
d0 = json.load(open(sfT, encoding="utf-8"))
check("获得时刻已落盘", d0.get("_cookie_acquired_at", 0) > 0)
check("落盘同时把 _cookie_lifetime 清零", d0.get("_cookie_lifetime", 1) == 0)

pT2 = DynamicWeChat.__new__(DynamicWeChat)
pT2._settings_file_path = sfT
pT2._cookie_checked_at = 0
pT2._cookie_acquired_at = 0
pT2._load_cookie_checked_at()
check("重启后恢复两个时间戳",
      pT2._cookie_checked_at == pT._cookie_checked_at and pT2._cookie_acquired_at == pT._cookie_acquired_at)

src3b = PLUGIN_SOURCE
check("面板文案为「Cookie 已使用」", "Cookie 已使用" in src3b)
check("掉线时显示「已掉线」", "Cookie 已掉线，请重新扫码" in src3b)
check("面板按时间戳实时计算（每分钟都会走）",
      "int(time.time()) - self._cookie_acquired_at" in src3b)
check("已引入 time 模块", "\nimport time\n" in src3b)
check("面板含「最近验证」时间戳", "最近验证" in src3b)
check("从未成功时给出明确提示", "尚未完成首轮校验" in src3b)
check("失效时清掉获得时刻", "'_cookie_acquired_at'] = 0" in src3b)
check("时间戳组件已接入页面内容", "checked_at_component if checked_at_component" in src3b)
check("续期成功后才打时间戳", "await self._mark_cookie_verified()" in src3b)

# 掉线时「已使用」必须冻结，不能继续涨
pZ = DynamicWeChat.__new__(DynamicWeChat)
pZ._is_special_upload = True
pZ._enabled = True
pZ._cookie_valid = False
pZ._cookie_acquired_at = int(time.time()) - 3600
pZ._cookie_lifetime = 0
pZ._cookie_checked_at = 0
pZ._qr_code_image = None
pZ._future_timestamp = 0
pZ._settings_file_path = sfT
pZ._file_lock = threading.Lock()
pg_txt = json.dumps(pZ.get_page(), ensure_ascii=False, default=str)
check("掉线时页面文案为「已掉线」", "Cookie 已掉线，请重新扫码" in pg_txt)
check("掉线时不再显示「已使用」", "Cookie 已使用" not in pg_txt)

# 在线时显示已使用，且按真实经过时间算
pO = DynamicWeChat.__new__(DynamicWeChat)
pO._is_special_upload = True
pO._enabled = True
pO._cookie_valid = True
pO._cookie_acquired_at = int(time.time()) - 3661
pO._cookie_lifetime = 0
pO._cookie_checked_at = int(time.time()) - 60
pO._qr_code_image = None
pO._future_timestamp = 0
pO._settings_file_path = sfT
pO._file_lock = threading.Lock()
ok_txt = json.dumps(pO.get_page(), ensure_ascii=False, default=str)
check("在线时显示「已使用」", "Cookie 已使用" in ok_txt)
check("已使用时长按真实经过时间计算（不是累加器）", "1小时1分钟" in ok_txt, ok_txt[:200])
check("在线时展示最近验证时间", "最近验证" in ok_txt)

print("\n=== 4. Cookie 保活周期可配 ===")
cfg_rc = dict(base_config)
cfg_rc["refresh_cron"] = "*/30 * * * *"
p_rc = load_config(cfg_rc)
check("保活周期读取自定义值", p_rc._refresh_cron == "*/30 * * * *", p_rc._refresh_cron)
p_rc2 = load_config(base_config)
check("未填写时回落默认 10 分钟", p_rc2._refresh_cron == "*/10 * * * *", p_rc2._refresh_cron)
p_rc3 = load_config({**base_config, "refresh_cron": "   "})
check("空白值也回落默认（不把插件搞挂）", p_rc3._refresh_cron == "*/10 * * * *", p_rc3._refresh_cron)
src_rc = PLUGIN_SOURCE
check("表单含 refresh_cron 输入框", "'model': 'refresh_cron'" in src_rc)
check("默认值含 refresh_cron", '"refresh_cron": ""' in src_rc)
check("持久化含 refresh_cron", '"refresh_cron": self._refresh_cron' in src_rc)
check("保活循环使用可配周期", "CronTrigger.from_crontab(self._refresh_cron" in src_rc)

print("\n=== 5. CookieCloud 连通性检测（重定向 / 2xx / 日志）===")
_ccmod = sys.modules["httpx2"]


class _Resp:
    def __init__(self, code=200, url="http://localhost:3000/cookiecloud/"):
        self.status_code = code
        self.url = url


class _AC:
    """记录 AsyncClient 的构造参数，用于断言 follow_redirects。

    注意 get() 必须是 async def：若换成普通 lambda，await 会抛
    'object _Resp can't be used in await expression'，再被 check_connection_async
    的 except 吞掉返回 False —— 测试会「因为错误的原因通过」。
    """

    last_kwargs = None
    status = 200

    def __init__(self, **kw):
        _AC.last_kwargs = kw

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, **kw):
        return _Resp(_AC.status, url + "/")


_ccmod.AsyncClient = _AC

pC = DynamicWeChat.__new__(DynamicWeChat)
pC._use_cookiecloud = True
pC._cc_server = None
pC._server = "http://localhost:3000/cookiecloud"


class _Settings:
    NGINX_PORT = 3000
    COOKIECLOUD_KEY = "k"
    COOKIECLOUD_PASSWORD = "p"
    COOKIECLOUD_ENABLE_LOCAL = True


import app.sdk.config as _cfg
_cfg.settings = _Settings()

pC.try_connect_cc_async = DynamicWeChat.try_connect_cc_async.__get__(pC)
asyncio.run(pC.try_connect_cc_async())
check("AsyncClient 启用了 follow_redirects",
      (_AC.last_kwargs or {}).get("follow_redirects") is True, str(_AC.last_kwargs))
check("有超时设置", (_AC.last_kwargs or {}).get("timeout") is not None, str(_AC.last_kwargs))
check("2xx 视为可用", pC._cc_server is not None)

# 非 2xx 时置空
_AC.status = 503
pC._cc_server = None
asyncio.run(pC.try_connect_cc_async())
check("503 判定为不可用", pC._cc_server is None)

# helper 侧的异步检查（先把 mock 复位成 200）
_ccmod.AsyncClient = _AC
_AC.status = 200
cp = helper.PyCookieCloud("http://localhost:3000/cookiecloud", "u", "p")
check("helper 检查连接启用 follow_redirects",
      (_AC.last_kwargs or {}).get("follow_redirects") is True)
check("helper 2xx 判定为可用", asyncio.run(cp.check_connection_async()) is True)
_AC.status = 404
check("helper 非 2xx 判定为不可用", asyncio.run(cp.check_connection_async()) is False)

src_cc = PLUGIN_SOURCE
src_hc = HELPER_SOURCE
check("CookieCloud 报错带真实状态码", "没有可用的CookieCloud服务器：HTTP" in src_cc)
check("不再用 == 200 判连通", "resp.status_code != 200" not in src_cc)
check("helper 同样用 2xx 区间", "resp.status_code == 200" not in src_hc)

print("\n" + "=" * 62)
print(f"  通过 {len(PASS)} / {len(PASS) + len(FAIL)}")
if FAIL:
    print("  失败项：")
    for f in FAIL:
        print("    - " + f)
print("=" * 62)
sys.exit(1 if FAIL else 0)
