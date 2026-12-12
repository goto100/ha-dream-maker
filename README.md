# 造梦者 · Home Assistant

将旧版《造梦者新风》账号中的空气质量监测器接入 Home Assistant。集成通过 HTTPS 直接访问造梦者 V2 服务，支持温度、相对湿度、PM2.5 和 CO₂。

## 接入

1. 将 `https://github.com/goto100/ha-dream-maker` 作为「集成」添加到 HACS 或 Home Assistant 社区市场，安装 **Dream Maker**。手动安装时，将 `custom_components/dream_maker_cloud` 复制到 `/config/custom_components/`。按下节配置本实例的应用授权。
2. 首次安装后重启 HA Core，打开[造梦者配置向导](https://my.home-assistant.io/redirect/config_flow_start/?domain=dream_maker_cloud)。
3. 输入旧版 App 使用的手机号和密码。集成会读取此账号有权访问的房间，按监测器创建设备。

每台设备每 5 分钟读取一次房间详情，四个传感器共享这次请求。设备离线或云端采样超过 15 分钟时，对应传感器显示不可用。会话过期后，集成会用该账号重新登录。HA 保存用于 V2 登录的密码摘要，备份应按账号凭据保管。

在旧版 App 中新添加监测器后，到「设置 → 设备与服务 → Dream Maker」重新加载账号，HA 会重新读取房间列表。

从 1.x 升级时，需在上述配置向导中登录造梦者账号。原有 Aqara 版本和 2.x 使用不同的集成域。请先核对新传感器以及自动化、仪表盘和家庭桥接引用，再移除旧的 Dream Maker 配置项。

## 本机应用配置

集成从 HA 配置目录中的 `dream_maker_cloud.local.yaml` 读取应用授权。部署时将项目获准使用的两个值写入该文件，并将文件权限设为 `0600`。此文件独立于集成安装目录，更新集成会保留它。

```yaml
app_name: "<项目的 V2 应用名称>"
auth_key: "<项目的 V2 AuthKey>"
```

修改本机应用授权后，重新加载集成即可。集成使用云端设备标识关联同一台监测器，改名和重新登录都会保留它在 HA 中的实体记录。

## 许可证

[MIT](LICENSE)
