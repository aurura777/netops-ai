# 园区交换机常见故障排查手册

## 1. 端口 up 但 ping 不通

现象：接口物理状态为 UP，但对端无法 ping 通。

排查顺序：
第一步，确认端口 VLAN 归属。access 口检查 port default vlan 是否划对；trunk 口检查是否 permit 了对应 VLAN。
第二步，确认接口 IP 与掩码。display ip interface 查看地址是否与对端同网段。
第三步，检查 ARP 表。display arp 看是否学到对端 MAC。学不到说明二层不通。
第四步，检查端口隔离与 ACL。display port-isolate group all 与 display acl all。
第五步，检查生成树状态。display stp interface 查看是否处于 DISCARDING。

常见误判：端口指示灯亮不等于链路正常，光模块收发光功率异常时端口仍可能显示 UP。

## 2. 接口频繁 up/down

现象：日志中大量 LINK-3-UPDOWN 记录，业务间歇性中断。

原因通常是物理层：网线水晶头氧化、光模块老化、对端设备重启、或者双工不匹配。

处理：先看 display interface 的错包和 CRC 计数，如果持续增长，优先更换跳线或光模块。若错包不增长，检查两端速率双工是否为自协商且结果一致。

## 3. CPU 占用持续偏高

现象：display cpu-usage 显示持续 80% 以上，设备响应变慢。

排查：
第一，查看占用最高的进程。
第二，检查是否存在广播风暴或二层环路，可看接口流量与 MAC 漂移记录。
第三，检查是否有大量 ARP 或 ICMP 报文上送 CPU，必要时配置限速。
第四，确认是否开启了大量 ACL 或流量统计功能。

注意：部分型号在开启 NetStream 采样后 CPU 会明显上升，属于预期行为。

## 4. 无法登录设备

现象：SSH 或 Telnet 连接超时或认证失败。

排查：确认管理 VLAN 与地址可达；检查 VTY 用户数是否已满；检查 ACL 是否拦截了管理网段；确认 AAA 配置与本地用户是否存在。

## 5. 光模块告警

现象：光模块收光功率低于 -20dBm 时触发告警。