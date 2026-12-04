#!/usr/bin/env python3
"""
Serv00 & CT8 统一保活脚本
支持多账号批量登录，自动发送 Telegram 通知
"""

import json
import asyncio
import os
from datetime import datetime, timedelta
from typing import List, Dict
import random

# 异步库
import aiofiles
from pyppeteer import launch

# 同步库
import requests

# ==================== 配置 ====================
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.getenv('TELEGRAM_CHAT_ID')

# ==================== 工具类 ====================
class Telegram:
    """Telegram 通知工具"""

    def __init__(self):
        self.token = TELEGRAM_BOT_TOKEN
        self.chat_id = TELEGRAM_CHAT_ID
        self.enabled = bool(self.token and self.chat_id)

        if not self.enabled:
            print('未配置 Telegram Bot Token 或 Chat ID，跳过通知')

    def send(self, message: str):
        """发送文本消息"""
        if not self.enabled:
            return

        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload = {
            'chat_id': self.chat_id,
            'text': message,
            'parse_mode': 'HTML'
        }

        try:
            response = requests.post(url, json=payload, timeout=30)
            if response.status_code == 200:
                print('✅ Telegram 消息发送成功')
            else:
                print(f"❌ 发送 Telegram 消息失败: {response.status_code} - {response.text}")
        except Exception as e:
            print(f"❌ 发送 Telegram 消息时出错: {e}")

    def send_photo(self, photo_path: str, caption: str = ""):
        """发送图片"""
        if not self.enabled or not os.path.exists(photo_path):
            return

        url = f"https://api.telegram.org/bot{self.token}/sendPhoto"

        try:
            with open(photo_path, 'rb') as f:
                files = {'photo': f}
                data = {'chat_id': self.chat_id, 'caption': caption[:1024]}
                response = requests.post(url, data=data, files=files, timeout=60)

                if response.status_code != 200:
                    print(f"发送图片失败: {response.text}")
        except Exception as e:
            print(f"发送图片时出错: {e}")


def format_to_iso(date):
    """格式化日期为 ISO 格式字符串"""
    return date.strftime('%Y-%m-%d %H:%M:%S')


async def delay_time(ms):
    """延时函数，单位毫秒"""
    await asyncio.sleep(ms / 1000)


# ==================== Serv00 登录 ====================
class Serv00Login:
    """Serv00/CT8 登录处理"""

    def __init__(self, telegram: Telegram):
        self.tg = telegram
        self.browser = None
        self.message = ''

    async def login_account(self, username: str, password: str, panelnum: str) -> bool:
        """
        登录单个 Serv00 账号

        Args:
            username: 用户名
            password: 密码
            panelnum: 面板编号

        Returns:
            bool: 登录是否成功
        """
        page = None
        try:
            # 如果浏览器未启动，则启动浏览器
            if not self.browser:
                self.browser = await launch(
                    headless=True,
                    args=['--no-sandbox', '--disable-setuid-sandbox']
                )

            page = await self.browser.newPage()
            url = f'https://panel{panelnum}.serv00.com/login/?next=/'
            await page.goto(url)

            # 等待登录表单加载
            await page.waitForSelector('#id_username', {'visible': True, 'timeout': 10000})
            await page.waitForSelector('#id_password', {'visible': True, 'timeout': 10000})

            # 清空并输入账号和密码（使用 evaluate 直接设置 value，更可靠）
            await page.evaluate(f'''() => {{
                document.querySelector('#id_username').value = '{username}';
                document.querySelector('#id_password').value = '{password}';
            }}''')

            # 等待表单加载完成
            await asyncio.sleep(1)

            # 尝试新的登录按钮选择器（优先使用 data-login-form 属性）
            login_button = None
            selectors = [
                'form[data-login-form] button[type="submit"]',  # 新网页结构
                'button[type="submit"]',
                'button.button--primary',
                'input[type="submit"]',
                '#submit'
            ]

            for selector in selectors:
                try:
                    login_button = await page.querySelector(selector)
                    if login_button:
                        # 等待按钮可见
                        await page.waitForSelector(selector, {'visible': True, 'timeout': 5000})
                        print(f'找到登录按钮: {selector}')
                        break
                except:
                    continue

            if not login_button:
                raise Exception('无法找到登录按钮')

            # 使用 Promise.all 并发执行点击和等待跳转（更稳定）
            await asyncio.gather(
                page.waitForNavigation({'waitUntil': 'domcontentloaded'}),
                page.evaluate('(button) => button.click()', login_button)
            )

            # 等待页面加载完成
            await asyncio.sleep(2)

            # 判断是否登录成功（多重判断）
            current_url = page.url or ''
            page_title = await page.title() or ''

            # 检查登出按钮是否存在
            logout_button = await page.querySelector('a[href="/logout/"]')

            # 检查页面内容中的成功指标
            page_content = await page.content() or ''
            success_indicators = ['dashboard', 'panel', 'account', 'welcome', 'strona główna', 'logged', 'profile']
            error_indicators = ['error', 'błąd', 'invalid', 'failed', 'unauthorized', 'forbidden']

            # 判断登录是否成功（优先级从高到低）
            is_logged_in = False

            # 方法1: 检查登出按钮（最可靠的判断方式）
            if logout_button:
                is_logged_in = True
                print(f'✅ 检测到登出按钮，登录成功')
                return is_logged_in  # 直接返回，不再检查错误信息

            # 方法2: 检查 URL 中的成功指标
            if any(indicator in current_url.lower() for indicator in success_indicators):
                is_logged_in = True
                print(f'✅ URL 包含成功指标，登录成功: {current_url}')
                return is_logged_in

            # 方法3: 检查页面标题
            if any(indicator in page_title.lower() for indicator in success_indicators):
                is_logged_in = True
                print(f'✅ 页面标题包含成功指标，登录成功: {page_title}')
                return is_logged_in

            # 方法4: 检查页面内容
            if any(indicator in page_content.lower() for indicator in success_indicators):
                is_logged_in = True
                print(f'✅ 页面内容包含成功指标，登录成功')
                return is_logged_in

            # 方法5: 检查是否有错误信息（只有在没有成功指标时才检查）
            if any(indicator in page_content.lower() for indicator in error_indicators):
                is_logged_in = False
                print(f'❌ 页面包含错误信息，登录失败')
                return is_logged_in

            # 如果没有明确的成功或失败指标，返回 False
            print(f'⚠️ 无法确定登录状态，URL: {current_url}')
            return False

        except Exception as e:
            print(f'账号 {username} 登录时出现错误: {e}')
            return False

        finally:
            if page:
                await page.close()

    async def run(self, accounts: List[Dict]):
        """
        批量登录 Serv00 账号

        Args:
            accounts: 账号列表，格式 [{"username": "...", "password": "...", "panelnum": "..."}]
        """
        if not accounts:
            print('没有 Serv00 账号需要登录')
            return

        print('\n' + '='*50)
        print('开始 Serv00/CT8 账号登录')
        print('='*50 + '\n')

        success_accounts = []
        failed_accounts = []

        for account in accounts:
            username = account['username']
            password = account['password']
            panelnum = account['panelnum']

            print(f'正在登录账号: {username} (panel{panelnum})')
            is_logged_in = await self.login_account(username, password, panelnum)

            if is_logged_in:
                success_accounts.append(f'{username} (panel{panelnum})')
                print(f'✅ 账号 {username} 登录成功')
            else:
                failed_accounts.append(f'{username} (panel{panelnum})')
                print(f'❌ 账号 {username} 登录失败')

            # 随机延时 1-8 秒
            delay = random.randint(1000, 8000)
            print(f'等待 {delay/1000:.1f} 秒后继续...\n')
            await delay_time(delay)

        # 关闭浏览器
        if self.browser:
            await self.browser.close()
            self.browser = None

        print('='*50)
        print('Serv00 登录完成!')
        print('='*50 + '\n')

        # 构建简洁的通知消息
        now_time = format_to_iso(datetime.utcnow() + timedelta(hours=8))
        message = f'🔐 <b>Serv00/CT8 自动登录</b>\n\n'
        message += f'<b>时间:</b> {now_time}\n'
        message += f'<b>总计:</b> {len(accounts)} 个账号\n'
        message += f'<b>成功:</b> {len(success_accounts)} ✅\n'
        message += f'<b>失败:</b> {len(failed_accounts)} ❌\n'

        if success_accounts:
            message += f'\n<b>成功账号:</b>\n'
            for acc in success_accounts:
                message += f'  • {acc}\n'

        if failed_accounts:
            message += f'\n<b>失败账号:</b>\n'
            for acc in failed_accounts:
                message += f'  • {acc}\n'

        # 发送通知
        self.tg.send(message)


# ==================== 主程序 ====================
async def main():
    """主函数"""
    print('\n' + '='*60)
    print('Serv00 & CT8 统一保活脚本')
    print('='*60 + '\n')

    # 初始化 Telegram
    telegram = Telegram()

    # 读取 Serv00 账号配置
    serv00_accounts = []
    try:
        async with aiofiles.open('accounts.json', mode='r', encoding='utf-8') as f:
            accounts_json = await f.read()
        serv00_accounts = json.loads(accounts_json)
        print(f'已加载 {len(serv00_accounts)} 个 Serv00 账号')
    except FileNotFoundError:
        print('未找到 accounts.json 文件，跳过 Serv00 登录')
    except Exception as e:
        print(f'读取 accounts.json 文件时出错: {e}')

    # 执行 Serv00 登录
    if serv00_accounts:
        serv00 = Serv00Login(telegram)
        await serv00.run(serv00_accounts)

    print('\n' + '='*60)
    print('所有保活任务完成!')
    print('='*60 + '\n')


if __name__ == '__main__':
    asyncio.run(main())
