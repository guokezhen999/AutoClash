import threading
from enum import Enum
from pathlib import Path

import pyautogui
from pynput import keyboard

from Utils.AutoOperations import getPosMoved, moveAndClick, sleepForRandomTime, moveTo
from Utils.WindowTools import getWindowInfo, activateApp, captureScreenRegion
from Detections.DetectionTarget import findTargetSingle
from Detections.DetectionOCR import findAllTextInRelativeRegion, checkTextInRelativeRegion


class Browser(Enum):
    SAFARI = 0
    CHROME = 1

class AutoStore:
    def __init__(self, browser):
        self.browser = browser
        self.account_list = []

        # 结束标志
        self.stop = threading.Event()
        self.listener = keyboard.Listener(on_press=self.pressEsc)
        self.listener.start()

        current_path = Path(__file__)
        self.current_dir = current_path.parent
        self.window_region = self.activate_browser()
        self.screenshot_path = (self.current_dir / 'cache/store_screenshot.png').resolve()
        self.store_res_dir = (self.current_dir / 'res/store').resolve()

        self.unknown_list = ['远']
        self.account_list_safari = [
            # 0    1     2    3。   4。    5。   6。  7。   8。   9
            '肥', '庆', '送', '毛', '尿', '爱', '乳', '皇', '勇', '八',
            '萨', '沼', '近', 'My', 'Lo', '78', '定', '倒', '洗', '太',
            '独', '加', '救', 'Mu', 'ta', 'yt', 'a7', 'mr', 'a8', 'na',
            'pre', 'GC',  '15', '16', '17', '18', '代', '看', '也', 'mo'
        ]

        self.account_list_chrome = []
        self.account_list = self.account_list_safari if self.browser == Browser.SAFARI else self.account_list_chrome
        self.current_account_idx = 37
        self.current_account_name = self.account_list[self.current_account_idx]

    def run(self):
        while True:
            print("进入部落冲突商店")
            self.enter_coc_store()
            sleepForRandomTime(4.0, 4.1)
            print("收集奖励")
            self.collect_rewards()
            print(f"切换账号{self.current_account_name}")
            self.switch_account(self.current_account_name, self.account_list[self.current_account_idx + 1])
            sleepForRandomTime(3.0, 3.5)

    def enter_coc_store(self):
        self.capture_screen()
        template_path = (self.store_res_dir / 'coc_store.png').resolve()
        match = findTargetSingle(str(self.screenshot_path), str(template_path))
        if match is not None:
            pos = match.get('center')
            pos = getPosMoved(self.window_region, *pos)
            moveAndClick(*pos)

    def collect_rewards(self):
        moveTo(self.window_region[0] + self.window_region[2] / 2, self.window_region[1] + self.window_region[3] / 2)
        pyautogui.scroll(-20)
        sleepForRandomTime()
        self.capture_screen()
        matches = findAllTextInRelativeRegion(self.screenshot_path, lang='chi_sim', minConfidence=80)
        for match in matches:
            print(match['text'])
            if match["text"] == '奖励':
                pos = (match.get('original_center_x'), match.get('original_center_y'))
                pos = getPosMoved(self.window_region, *pos)
                moveAndClick(*pos)
                break
        sleepForRandomTime(1.0, 1.2)

        collect_flag = True
        template_path = (self.store_res_dir / 'collect.png').resolve()
        while collect_flag:
            self.capture_screen()
            match = findTargetSingle(str(self.screenshot_path), str(template_path))
            if match is not None:
                pos = match.get('center')
                pos = getPosMoved(self.window_region, *pos)
                moveAndClick(*pos)
                sleepForRandomTime(1.0, 1.5)
            else:
                collect_flag = False

        close_flag = True
        template_path = (self.store_res_dir / 'close_collect_reward.png').resolve()
        while close_flag:
            self.capture_screen()
            match = findTargetSingle(str(self.screenshot_path), str(template_path))
            if match is not None:
                pos = match.get('center')
                pos = getPosMoved(self.window_region, *pos)
                moveAndClick(*pos)
                sleepForRandomTime()
            else:
                close_flag = False

    def switch_account(self, current_name, next_name):
        moveTo(self.window_region[0] + self.window_region[2] / 2, self.window_region[1] + self.window_region[3] / 2)
        pyautogui.scroll(10)
        sleepForRandomTime()

        count = 0
        while True:
            self.capture_screen()
            template_path = (self.store_res_dir / 'switch_account_button.png').resolve()
            match = findTargetSingle(str(self.screenshot_path), str(template_path))
            if match is not None:
                pos = match.get('center')
                pos = getPosMoved(self.window_region, *pos)
                moveAndClick(*pos)
                sleepForRandomTime(1.0, 1.5)
                break
            count += 1
            sleepForRandomTime(1.5, 2.0)
            if count >= 3:
                return False

        # 寻找当前名字
        count = 0
        find = False
        while not find:
            self.capture_screen()
            matches = findAllTextInRelativeRegion(self.screenshot_path, lang='chi_sim', minConfidence=50)
            for match in matches:
                print(match['text'])
                if current_name in match['text']:
                    pos = (match.get('original_center_x'), match.get('original_center_y'))
                    pos = getPosMoved(self.window_region, *pos)
                    moveAndClick(*pos)
                    find = True
                    self.current_account_idx += 1
                    self.current_account_name = self.account_list[self.current_account_idx]
                    sleepForRandomTime(4.0, 4.1)
                    break
            if not find:
                count += 1
                sleepForRandomTime(1.5, 2.0)
                if count >= 3:
                    return False

        # 寻找切换账号
        count = 0
        find = False
        while not find:
            self.capture_screen()
            matches = findAllTextInRelativeRegion(self.screenshot_path, lang='chi_sim', minConfidence=30)
            for match in matches:
                if '切' in match['text']:
                    pos = (match.get('original_center_x'), match.get('original_center_y'))
                    pos = getPosMoved(self.window_region, *pos)
                    moveAndClick(*pos)
                    find = True
                    sleepForRandomTime(5.0, 5.5)
                    break
            if not find:
                count += 1
                sleepForRandomTime(1.5, 2.0)
                if count >= 3:
                    return False

        find = False
        while not find:
            self.capture_screen()
            matches = findAllTextInRelativeRegion(self.screenshot_path, lang='chi_sim', minConfidence=30)
            for match in matches:
                print(match['text'])
                if next_name in match['text']:
                    pos = (match.get('original_center_x'), match.get('original_center_y'))
                    pos = getPosMoved(self.window_region, *pos)
                    moveAndClick(*pos)
                    find = True
                    sleepForRandomTime(3.0, 3.1)
                    break
            if not find:
                moveTo(self.window_region[0] + self.window_region[2] / 2, self.window_region[1] + self.window_region[3] / 2)
                pyautogui.scroll(-5)
                sleepForRandomTime()
        return True

    def activate_browser(self):
        if self.browser == Browser.SAFARI:
            app = 'Safari浏览器'
        elif self.browser == Browser.CHROME:
            app = 'Google Chrome'
            activateApp(app)
        window = getWindowInfo(app)[0]
        bounds: dict = window.get('bounds')
        window_region = (bounds.get('X'), bounds.get('Y'), bounds.get('Width'), bounds.get('Height'))
        return window_region

    def capture_screen(self):
        captureScreenRegion(self.window_region, self.screenshot_path)

    def pressEsc(self, key):
        try:
            # 检查按下的键是否是 ESC 键
            if key == keyboard.Key.esc:
                print("\n[!] 检测到 ESC 键，准备停止脚本...")
                self.stop.set()
                return False
            return None
        except AttributeError:
            # 处理特殊按键可能没有 'char' 属性的情况
            return None

if __name__ == '__main__':
    auto_store = AutoStore(Browser.SAFARI)
    sleepForRandomTime()

    auto_store.run()

    auto_store.capture_screen()

    matches = findAllTextInRelativeRegion(auto_store.screenshot_path, minConfidence=30)
    for match in matches:
        print(match['text'])