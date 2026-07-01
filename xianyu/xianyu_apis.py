"""
闲鱼 API：Token 获取、登录状态检查
"""
import time

import requests
from loguru import logger

from .utils.xianyu_utils import generate_sign


class CookieExpiredError(Exception):
    """Cookie 已失效，需要重新登录"""


class XianyuApis:
    _H5_HEADERS = {
        "Host": "h5api.m.goofish.com",
        "accept": "application/json",
        "accept-language": "zh-CN,zh;q=0.9",
        "cache-control": "no-cache",
        "content-type": "application/x-www-form-urlencoded",
        "origin": "https://www.goofish.com",
        "pragma": "no-cache",
        "referer": "https://www.goofish.com/",
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-site",
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
        ),
    }

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'accept': 'application/json',
            'accept-language': 'zh-CN,zh;q=0.9',
            'cache-control': 'no-cache',
            'origin': 'https://www.goofish.com',
            'pragma': 'no-cache',
            'referer': 'https://www.goofish.com/',
            'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36',
        })

    def set_cookies_from_str(self, cookies_str: str) -> None:
        """从 cookie 字符串更新 session"""
        self.session.cookies.clear()
        for part in cookies_str.split("; "):
            part = part.strip()
            if "=" in part:
                name, _, value = part.partition("=")
                name, value = name.strip(), value.strip()
                if name:
                    self.session.cookies.set(name, value, domain=".goofish.com")

    def clear_duplicate_cookies(self) -> None:
        """清理重复的 cookies"""
        new_jar = requests.cookies.RequestsCookieJar()
        seen = set()
        for c in reversed(list(self.session.cookies)):
            if c.name not in seen:
                new_jar.set_cookie(c)
                seen.add(c.name)
        self.session.cookies = new_jar

    def has_login(self, retry_count: int = 0) -> bool:
        """调用 hasLogin.do 检查登录状态"""
        if retry_count >= 2:
            return False
        try:
            url = 'https://passport.goofish.com/newlogin/hasLogin.do'
            params = {'appName': 'xianyu', 'fromSite': '77'}
            data = {
                'hid': self.session.cookies.get('unb', ''),
                'ltl': 'true',
                'appName': 'xianyu',
                'appEntrance': 'web',
                '_csrf_token': self.session.cookies.get('XSRF-TOKEN', ''),
                'umidToken': '',
                'hsiz': self.session.cookies.get('cookie2', ''),
                'bizParams': 'taobaoBizLoginFrom=web',
                'mainPage': 'false',
                'isMobile': 'false',
                'lang': 'zh_CN',
                'returnUrl': '',
                'fromSite': '77',
                'isIframe': 'true',
                'documentReferer': 'https://www.goofish.com/',
                'defaultView': 'hasLogin',
                'umidTag': 'SERVER',
                'deviceId': self.session.cookies.get('cna', ''),
            }
            resp = self.session.post(url, params=params, data=data)
            res = resp.json()
            if res.get('content', {}).get('success'):
                self.clear_duplicate_cookies()
                return True
            time.sleep(0.5)
            return self.has_login(retry_count + 1)
        except Exception as e:
            logger.error(f"Login 检查异常: {e}")
            time.sleep(0.5)
            return self.has_login(retry_count + 1)

    def refresh_loginuser_session(self) -> tuple[dict, bool]:
        """
        调用 mtop.taobao.idlemessage.pc.loginuser.get，由服务端 Set-Cookie 刷新 _m_h5_tk 等会话，
        用于长驻进程保活（对齐 XianYuApis refresh_token）。

        返回 (body, had_set_cookie)。仅当响应含 Set-Cookie 时 had_set_cookie 为 True，
        表示服务端下发了新 cookie，上层可据此再拉 IM token 并重连 WebSocket。
        """
        params = {
            'jsv': '2.7.2',
            'appKey': '34839810',
            't': str(int(time.time()) * 1000),
            'sign': '',
            'v': '1.0',
            'type': 'originaljson',
            'accountSite': 'xianyu',
            'dataType': 'json',
            'timeout': '20000',
            'api': 'mtop.taobao.idlemessage.pc.loginuser.get',
            'sessionOption': 'AutoLoginOnly',
            'spm_cnt': 'a21ybx.im.0.0',
        }
        data_val = '{}'
        data = {'data': data_val}
        raw_tk = self.session.cookies.get('_m_h5_tk', '') or ''
        token = raw_tk.split('_')[0] if raw_tk else ''
        if not token:
            logger.info(
                "[mtop] refresh_loginuser_session: 无 _m_h5_tk，跳过请求 | "
                f"_m_h5_tk_raw={raw_tk!r}"
            )
            return {}, False
        params['sign'] = generate_sign(params['t'], token, data_val)
        logger.info(
            "[mtop] refresh_loginuser_session: 请求 loginuser.get | "
            f"t={params['t'][:13]}... sign_prefix={params['sign'][:8]}..."
        )
        resp = self.session.post(
            'https://h5api.m.goofish.com/h5/mtop.taobao.idlemessage.pc.loginuser.get/1.0/',
            params=params,
            data=data,
            headers=self._H5_HEADERS,
        )
        had_set_cookie = 'Set-Cookie' in resp.headers
        if had_set_cookie:
            self.clear_duplicate_cookies()
        try:
            body = resp.json()
        except Exception as e:
            logger.info(f"[mtop] refresh_loginuser_session: 解析 JSON 失败 | {e} | status={resp.status_code}")
            return {}, had_set_cookie
        if not isinstance(body, dict):
            body = {}
        logger.info(
            "[mtop] refresh_loginuser_session: 响应 | "
            f"status={resp.status_code} set_cookie={had_set_cookie} ret={body.get('ret')}"
        )
        return body, had_set_cookie

    def get_token(self, device_id: str, retry_count: int = 0) -> dict:
        """获取消息 Token"""
        if retry_count >= 2:
            if self.has_login():
                return self.get_token(device_id, 0)
            raise CookieExpiredError("Cookie 已失效，请在浏览器中重新登录闲鱼")

        params = {
            'jsv': '2.7.2',
            'appKey': '34839810',
            't': str(int(time.time()) * 1000),
            'sign': '',
            'v': '1.0',
            'type': 'originaljson',
            'accountSite': 'xianyu',
            'dataType': 'json',
            'timeout': '20000',
            'api': 'mtop.taobao.idlemessage.pc.login.token',
            'sessionOption': 'AutoLoginOnly',
            'spm_cnt': 'a21ybx.im.0.0',
        }
        data_val = '{"appKey":"444e9908a51d1cb236a27862abc769c9","deviceId":"' + device_id + '"}'
        data = {'data': data_val}
        raw_tk = self.session.cookies.get('_m_h5_tk', '') or ''
        token = raw_tk.split('_')[0] if raw_tk else ''
        params['sign'] = generate_sign(params['t'], token, data_val)

        try:
            resp = self.session.post(
                'https://h5api.m.goofish.com/h5/mtop.taobao.idlemessage.pc.login.token/1.0/',
                params=params,
                data=data,
                headers=self._H5_HEADERS,
            )
            res = resp.json()
            if not isinstance(res, dict):
                return self.get_token(device_id, retry_count + 1)

            ret_value = res.get('ret', [])
            if any('SUCCESS::调用成功' in r for r in ret_value):
                logger.info("Token 获取成功")
                return res

            if any('令牌过期' in str(r) for r in ret_value):
                h5_prefix = (raw_tk.split('_')[0][:8] + '...') if raw_tk else '(empty)'
                logger.info(
                    "[mtop] get_token: 检测到令牌过期 | "
                    f"retry_count={retry_count} device_id={device_id[:12]}... "
                    f"_m_h5_tk_prefix={h5_prefix} ret={ret_value}"
                )
                refresh_body, _refresh_set_cookie = self.refresh_loginuser_session()
                logger.info(
                    "[mtop] get_token: loginuser.get 已调用，准备重试 get_token | "
                    f"refresh_ret={refresh_body.get('ret') if isinstance(refresh_body, dict) else refresh_body} "
                    f"set_cookie={_refresh_set_cookie}"
                )
                new_raw = self.session.cookies.get('_m_h5_tk', '') or ''
                logger.info(
                    "[mtop] get_token: 刷新后会话 _m_h5_tk | "
                    f"has_tk={bool(new_raw)} prefix={(new_raw.split('_')[0][:8] + '...') if new_raw else 'n/a'}"
                )
                return self.get_token(device_id, retry_count)

            error_msg = str(ret_value)
            if 'RGV587_ERROR' in error_msg or '被挤爆啦' in error_msg:
                raise CookieExpiredError(
                    "触发风控，请关闭本程序，在闲鱼网页版点击消息、完成滑块验证后重新运行"
                )

            if 'Set-Cookie' in resp.headers:
                self.clear_duplicate_cookies()
            time.sleep(0.5)
            return self.get_token(device_id, retry_count + 1)
        except CookieExpiredError:
            raise
        except Exception as e:
            logger.error(f"Token 请求异常: {e}")
            time.sleep(0.5)
            return self.get_token(device_id, retry_count + 1)

    def get_item_info(self, item_id: str, retry_count: int = 0) -> dict:
        """获取商品信息"""
        if retry_count >= 3:
            logger.error("获取商品信息失败，重试次数过多")
            return {"error": "获取商品信息失败，重试次数过多"}

        params = {
            "jsv": "2.7.2",
            "appKey": "34839810",
            "t": str(int(time.time()) * 1000),
            "sign": "",
            "v": "1.0",
            "type": "originaljson",
            "accountSite": "xianyu",
            "dataType": "json",
            "timeout": "20000",
            "api": "mtop.taobao.idle.pc.detail",
            "sessionOption": "AutoLoginOnly",
            "spm_cnt": "a21ybx.im.0.0",
        }
        data_val = '{"itemId":"' + item_id + '"}'
        data = {"data": data_val}
        token = self.session.cookies.get("_m_h5_tk", "").split("_")[0]
        params["sign"] = generate_sign(params["t"], token, data_val)

        try:
            resp = self.session.post(
                "https://h5api.m.goofish.com/h5/mtop.taobao.idle.pc.detail/1.0/",
                params=params,
                data=data,
            )
            res = resp.json()
            if not isinstance(res, dict):
                return self.get_item_info(item_id, retry_count + 1)
            ret_value = res.get("ret", [])
            if not any("SUCCESS::调用成功" in r for r in ret_value):
                logger.warning(f"商品信息 API 调用失败: {ret_value}")
                if "Set-Cookie" in resp.headers:
                    self.clear_duplicate_cookies()
                time.sleep(0.5)
                return self.get_item_info(item_id, retry_count + 1)
            logger.debug(f"商品信息获取成功: {item_id}")
            return res
        except Exception as e:
            logger.error(f"商品信息请求异常: {e}")
            time.sleep(0.5)
            return self.get_item_info(item_id, retry_count + 1)
