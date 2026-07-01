# License 认证客户端 SDK

对认证服务器的 activate、heartbeat、deactivate、devices 接口封装，并对 2xx 响应的 `X-Response-Signature` 做 RSA 验签，验签通过才返回结果。

**缺省公钥**：包内带 `default_public_key.pem`，与服务端缺省私钥成对；构造 `LicenseClient(base_url, public_key=None)` 时不传 `public_key` 即使用该公钥（仅适合开发/联调，生产请使用自有密钥）。

## 使用（本项目中）

```python
from license_client_sdk import LicenseClient, InvalidResponseSignature

# 不传 public_key 时使用包内 default_public_key.pem
client = LicenseClient(base_url="https://license.example.com")

# 激活
result = client.activate(
    license_key="你的激活码",
    machine_fingerprint="设备指纹",
    machine_name="机器名",  # 可选
    os_info="系统信息",     # 可选
    app_version="1.0.0",   # 可选
)
# result: dict，含 session_token、license、heartbeat_interval、grace_period 等

# 心跳（激活后）
heartbeat = client.heartbeat()  # dict: status, next_heartbeat, server_time 等
```

若服务器未返回 `X-Response-Signature` 或验签失败，SDK 会抛出 `InvalidResponseSignature`。
