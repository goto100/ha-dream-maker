# 造梦者 · Home Assistant

从造梦者 V2 云端读取空气质量监测器的温度、相对湿度、PM2.5 和 CO₂。每台设备的四项传感器共用一次房间详情查询。轮询间隔为 5 分钟，设备离线或采样超过 15 分钟时会显示不可用。

## 应用授权

旧版《造梦者新风》的 V2 登录接口同时校验应用身份和用户账号。部署方需要为自己的项目取得可用于此用途的 V2 应用名称和 AuthKey，并在 HA 实例配置一次。当前还没有已核实的自助申请入口。[社区登录流程参考](https://github.com/smc326/dream_maker/blob/cb06b5386f1a57c21019ce7483c4bc5afb9ec085/custom_components/dream_maker/core/client.py#L81-L105)

在 HA 的 `configuration.yaml` 添加以下配置，然后在 `secrets.yaml` 中填入本项目获得的两个值。

```yaml
dream_maker_aqara:
  app_name: !secret dream_maker_v2_app_name
  auth_key: !secret dream_maker_v2_auth_key
```

## 配置账号

1. 通过 HACS 安装对应版本，或将 `custom_components/dream_maker_aqara` 复制到 HA 的 `/config/custom_components/`。首次安装后重启 HA Core，使应用授权配置和集成生效。[在 HACS 中打开仓库](https://my.home-assistant.io/redirect/hacs_repository/?owner=goto100&repository=ha-dream-maker&category=integration)
2. 在「设置 → 设备与服务 → 添加集成 → 造梦者」中输入旧版 App 的手机号和密码。集成通过 HTTPS 直接登录造梦者并查询该账号的房间。
3. 在造梦者集成的设备列表查看四项传感器。账号新增设备后，重新加载该配置条目以再次发现设备。

HA 保存手机号和 V2 登录需要的密码摘要。密码摘要可以用于登录，应按密码保管。用户会话仅保存在内存中，服务端拒绝旧会话时集成会自动重新登录并重试一次。

## 从 1.x 升级

保留原造梦者配置条目，在其「重新验证」提示中登录。集成用硬件标识匹配已有设备，保留实体 ID 和历史。如果 V2 的标识不同，配置界面会要求手动匹配。尚未在 V2 账号中出现的旧设备会继续保留在注册表中。

此升级适用于本仓库的 `dream_maker_aqara` 条目。早期私有版本使用其他集成域，迁移它的实体需要单独核对归属。

## 接口

读数来自 `GET /APIServerV2/room/info/{room_id}` 的 `data.checker_status.status`。其中 `temp` 是温度（°C），`rh` 是相对湿度（%），`pm25` 是 PM2.5（µg/m³），`co2` 是二氧化碳浓度（ppm）。`checker_status.update_time` 是这组读数的采样时间。

## 许可证

[MIT 许可证](LICENSE)
