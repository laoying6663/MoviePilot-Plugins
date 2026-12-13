import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, MagicMock


async def check_trusted_ip_update(
    check, new_plugin, settings_store, wan_parser, *, supports_delayed_notice=True
):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "settings.json"
        previous_ip = "8.8.4.4"
        fresh_ips = "9.9.9.9;1.1.1.1"
        settings_store.write_settings(path, {
            "WECHAT_NOW_IP": previous_ip,
            "ips": [previous_ip],
            "url_ip": ["4.2.2.2"],
        })
        plugin = new_plugin(
            path, _enabled=True, _input_id_list="app-one, app-two, app-two, ||wan2",
            _current_ip_address=previous_ip, wan2=wan_parser(path, max_ips=2),
        )
        change_ip = plugin.ChangeIP = AsyncMock()
        plugin.get_ip_from_url = AsyncMock(return_value=(None, "获取IP失败"))
        await plugin.check()
        check("探测失败时不使用上次保存的出口 IP", not change_ip.called)

        plugin.get_ip_from_url.return_value = ("https://example.invalid", fresh_ips)
        plugin.get_ip_from_url.reset_mock()
        await plugin.check()
        check("本轮只探测一次，并把当前出口优先的结果交给更新流程",
              plugin.get_ip_from_url.await_count == 1 and change_ip.await_args.args == (fresh_ips,))
        check("探测阶段不提前保存待更新 IP",
              settings_store.read_settings(path)["ips"] == [previous_ip])

        page = MagicMock()
        page.goto = AsyncMock()
        page.wait_for_selector = AsyncMock(return_value=MagicMock(click=AsyncMock()))
        textarea = MagicMock(fill=AsyncMock(), wait_for=AsyncMock())
        confirm = MagicMock(click=AsyncMock())
        page.locator.side_effect = lambda selector: textarea if selector.startswith("textarea") else confirm
        textarea.wait_for.side_effect = [TimeoutError("保存对话框未关闭"), None]
        await plugin.click_app_management_buttons(page, fresh_ips)
        settings = settings_store.read_settings(path)
        check("第一个应用保存失败后仍尝试第二个，重复 ID 只更新一次",
              page.goto.await_count == 2 and confirm.click.await_count == 2)
        check("部分应用失败时保留上次成功状态",
              not plugin._ip_changed and plugin._current_ip_address == previous_ip
              and settings["WECHAT_NOW_IP"] == previous_ip and settings["ips"] == [previous_ip])

        textarea.wait_for.side_effect = None
        await plugin.click_app_management_buttons(page, fresh_ips)
        settings = settings_store.read_settings(path)
        check("所有应用保存后同步内存和多出口记录",
              plugin._ip_changed and settings["WECHAT_NOW_IP"] == fresh_ips
              and settings["ips"] == fresh_ips.split(";"))
        check("同一组 IP 顺序变化时跳过重复更新",
              await plugin.CheckIP() is None)

        if supports_delayed_notice:
            other_ips = "4.2.2.2;8.8.8.8"
            plugin._await_ip = True
            await plugin._send_cookie_false()
            check("延迟通知打开时先记录 Cookie 失效，暂不发送",
                  not plugin._cookie_valid and not plugin.systemmessage.put.called)
            plugin.get_ip_from_url.return_value = ("https://example.invalid", other_ips)
            await plugin.check()
            check("检测到公网 IP 改变后才通知", plugin.systemmessage.put.call_count == 1)
        else:
            calls = plugin.post_message.call_args_list
            check("每个成功更新的应用都通过宿主微信通知",
                  len(calls) == 2
                  and all(call.kwargs["channel"].name == "Wechat"
                          and call.kwargs["title"] == "更新可信IP成功" for call in calls))

        launch_started = asyncio.Event()

        async def launch(**kwargs):
            launch_started.set()
            await asyncio.Event().wait()

        plugin._launch_browser_context_with_retry = AsyncMock(side_effect=launch)
        scan = asyncio.create_task(plugin.local_scanning())
        await launch_started.wait()
        await plugin.local_scanning()
        await plugin._push_qr_code_async(event=object())
        check("重复的本地扫码和远程推送共享同一扫码会话",
              plugin._launch_browser_context_with_retry.await_count == 1 and plugin._qr_running)
        scan.cancel()
        await asyncio.gather(scan, return_exceptions=True)
        check("取消扫码会释放会话锁", not plugin._qr_running and not plugin._qr_lock.locked())

        settings_store.update_settings(path, lambda data: data.update(_cookie=42))
        plugin._load_persisted_cookie()
        check("本地 Cookie 字段为数字时可继续初始化",
              "_cookie" not in settings_store.read_settings(path))
