#!/bin/bash
# ============================================================
# WeChat AI Buddy — 服务器一键部署脚本
# 适用于 Ubuntu 22.04 / Debian 12
# ============================================================

set -e

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo -e "${GREEN}============================================${NC}"
echo -e "${GREEN}  WeChat AI Buddy — 服务器部署${NC}"
echo -e "${GREEN}============================================${NC}"

# ---- 1. 安装系统依赖 ----
echo -e "${YELLOW}[1/5] 安装系统依赖...${NC}"
sudo apt update
sudo apt install -y python3 python3-pip python3-venv screen curl

# ---- 2. 创建项目目录 ----
echo -e "${YELLOW}[2/5] 创建项目目录...${NC}"
mkdir -p ~/wechat-ai-buddy

# 如果你是从本地上传的，跳过下面这步
# 如果直接在服务器上 git clone:
# cd ~ && git clone <你的仓库地址> wechat-ai-buddy

# ---- 3. 安装 Python 依赖 ----
echo -e "${YELLOW}[3/5] 安装 Python 依赖...${NC}"
cd ~/wechat-ai-buddy
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# ---- 4. 安装系统服务（开机自启） ----
echo -e "${YELLOW}[4/5] 配置 systemd 服务...${NC}"
SERVICE_FILE="/etc/systemd/system/wechat-ai-buddy.service"

sudo tee $SERVICE_FILE > /dev/null << 'SERVICE_EOF'
[Unit]
Description=WeChat AI Buddy
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=/root/wechat-ai-buddy
ExecStart=/root/wechat-ai-buddy/venv/bin/python /root/wechat-ai-buddy/main.py
Restart=always
RestartSec=10
StandardOutput=append:/root/wechat-ai-buddy/data/logs/service.log
StandardError=append:/root/wechat-ai-buddy/data/logs/service.log
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
SERVICE_EOF

sudo systemctl daemon-reload
sudo systemctl enable wechat-ai-buddy

# ---- 5. 配置防火墙 ----
echo -e "${YELLOW}[5/5] 配置防火墙...${NC}"
sudo ufw allow 8080/tcp 2>/dev/null || true

echo -e "${GREEN}============================================${NC}"
echo -e "${GREEN}  部署完成！${NC}"
echo -e "${GREEN}============================================${NC}"
echo ""
echo "下一步："
echo "  1. 把项目代码上传到 ~/wechat-ai-buddy/"
echo "  2. 编辑 config.yaml 填入 API Key"
echo "  3. 启动服务："
echo "     sudo systemctl start wechat-ai-buddy"
echo ""
echo "  4. 扫码登录："
echo "     浏览器打开 http://你的服务器IP:8080/login"
echo ""
echo "  查看日志："
echo "     sudo journalctl -u wechat-ai-buddy -f"
echo "  重启服务："
echo "     sudo systemctl restart wechat-ai-buddy"
