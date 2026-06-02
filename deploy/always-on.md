# 手机随时聊，电脑不用开 — 两个方案

---

## 方案一：Oracle Cloud 永久免费（¥0/月）

Oracle 提供**真正永久免费**的云服务器，适合跑 Python bot。

### 配置
- 4核 ARM / 24GB 内存
- 200GB 硬盘
- 永久免费，不需要续费

### 缺点
- 注册需要信用卡（验证用，不扣费）
- 国内访问偶尔有点慢
- 国内用户注册可能被拒（梯子注册可以）

### 注册步骤

1. 打开 https://www.oracle.com/cloud/free/
2. 点 **Start for free**
3. 填信息 + 信用卡验证
4. 创建 VM 实例：选 Ubuntu 22.04
5. SSH 登录后，照着 deploy/setup.sh 部署

### 部署命令

```bash
# SSH 登录后
sudo apt update && sudo apt install -y python3 python3-pip
cd ~
# 把代码传上去（用 scp 或 git clone）
cd wechat-ai-buddy
bash deploy/setup.sh
```

---

## 方案二：国内 VPS（最稳定，¥28/月）

不想折腾 Oracle，直接买个国内最便宜的：

| 平台 | 配置 | 价格 |
|------|------|------|
| 腾讯云轻量 | 2核2G | ~¥28/月（新用户） |
| 阿里云 ECS | 1核1G | ~¥34/月 |
| 京东云 | 2核2G | ~¥30/月 |

买完选 **Ubuntu 22.04** 系统，部署步骤完全一样：

```bash
cd /root/wechat-ai-buddy
bash deploy/setup.sh
sudo systemctl start wechat-ai-buddy
```

然后用手机浏览器打开 `http://服务器IP:8080/login` 扫码。

---

## 对比

| | Oracle 免费 | 国内 VPS | Cloudflare Tunnel |
|------|:--:|:--:|:--:|
| 价格 | ¥0 | ~¥28/月 | ¥0 |
| 电脑要开吗 | 不用 | 不用 | **要** |
| 国内访问 | 一般 | 快 | 快 |
| 稳定性 | 有时会回收 | 稳定 | 看你电脑 |
| 推荐 | ⭐⭐⭐ | ⭐⭐⭐⭐ | ⭐⭐ |

---

## 我建议

- **想省钱** → Oracle Cloud（免费永久，就是注册麻烦点）
- **求省心** → 腾讯云轻量（¥28/月，扫码支付，5分钟搞定）
- **先用着** → Cloudflare Tunnel（电脑开着的时候用用）
