import sys

from Detections.DetectionOCR import checkTextInRelativeRegion
from Environments.ClanWar import ClanWar
from Utils.WindowTools import getWindowInfo, captureScreenRegion, activateApp
from Environments.HomeVillage import HomeVillage
from Environments.ClanCapital import ClanCapital
from Environments.Login import Login
from Environments.HomeAttack import HomeAttack
from Utils.AutoOperations import sleepForRandomTime, getPosMoved, moveAndClick

from enum import Enum
from pynput import keyboard
import threading

APP = 'MuMu安卓设备'

class Enviroment(Enum):
    INIT = 0
    LOGIN = 1
    HOME = 2
    CAPITAL = 3
    HOME_ATTACK = 4

class AutoClash:
    def __init__(self):
        window = getWindowInfo(APP)[0]
        bounds: dict = window.get('bounds')
        activateApp(APP)

        self.windowX = bounds.get('X')
        self.windowY = bounds.get('Y')
        self.windowWidth = bounds.get('Width')
        self.windowHeight = bounds.get('Height')
        self.windowBounds = (self.windowX, self.windowY, self.windowWidth, self.windowHeight)

        self.screenShotPath = 'cache/screenShot.png'

        self.state = Enviroment.INIT

        self.home_village_flags = {
            "enterCapital": False,
            "attack": True,
            "sellMagicItem": False,
            "joinClanFlag": False,
            "goBack": False,
            "clanWar": False
        }

        self.login = Login(self.windowBounds)
        self.homeVillage = HomeVillage(self.windowBounds, **self.home_village_flags)
        self.homeAttack = HomeAttack(self.windowBounds)
        self.clanCapital = ClanCapital(self.windowBounds)
        self.clanWar = ClanWar(self.windowBounds)

        # 结束标志
        self.stop = threading.Event()
        self.listener = keyboard.Listener(on_press=self.pressEsc)
        self.listener.start()

        # 切号信息
        self.switchAccount = True
        # self.accountList = ['monica', 'Muth', 'SILENT', 'tau', 'a7',
        #                     'a8', 'nai', 'GC', 'pre', 'End',
        #                     '40', 'PIN', 'a19', 'a20', 'a21']
        self.accountList = ['40', 'PIN', 'a19', 'a20', 'a21', 'GC']
        # self.accountList = ['大', '独', '总', '时', '看', '也', '十', '从', '词']
        self.current_player_idx = 0
        self.current_player_name = self.accountList[self.current_player_idx]

        # 加入部落标签
        war_clan_1 = '#2RU0RVUQC'   # 四通桥烽火
        war_clan_2 = '#2J2JPPCR9'
        self.capital_clan = '#2RRCUVQQ9'
        self.join_clan_tag_for_war = {
            'monica': war_clan_1,
            'Muth': war_clan_1,
            'SILENT': war_clan_2,
            'tau': war_clan_1,
            'a7': war_clan_2,
            'a8': war_clan_2,
            'nai': war_clan_2,
            'GC': war_clan_2,
            'pre': war_clan_1,
            'End': war_clan_2,
            '40': war_clan_2,
            'PIN': war_clan_1,
            'a19': war_clan_1,
            'a20': war_clan_1,
            'a21': war_clan_1
        }

    def start(self):
        while not self.stop.isSet():
            self.captureScreen()
            self.state = self.testEnv()
            if self.state == Enviroment.LOGIN:
                self.login.enter()
                continue
            elif self.state == Enviroment.HOME:
                if self.processHomeVillage():
                    continue
            sleepForRandomTime(1.0, 1.1)

        self.listener.join()
        sys.exit(0)

    def testEnv(self):
        print("current player id: ", self.current_player_idx)
        print("current player name: ", self.current_player_name)
        if self.login.isComeBackPage():
            print("欢迎回来界面")
            return Enviroment.LOGIN
        elif self.login.isReloginPage():
            print("重新连接")
            pos = getPosMoved(self.windowBounds, 224, 300, half=False)
            moveAndClick(*pos)
            return Enviroment.INIT
        elif self.login.isCapitalAttackRewardPage():
            print("突袭奖励界面")
            self.login.closeCapitalAttackRewardPage()
            return Enviroment.HOME
        elif self.homeVillage.findHomeAttackButtonLoc():
            print("家乡界面")
            return Enviroment.HOME
        else:
            print("未匹配到界面")
            return Enviroment.INIT


    def processHomeVillage(self):
        self.captureScreen()
        if self.homeVillage.clanWar and self.homeVillage.joinClanFlag:
            self.homeVillage.joinClan(self.join_clan_tag_for_war[self.current_player_name])
            self.homeVillage.joinClanFlag = False
            sleepForRandomTime(2.0, 2.0)
            return None
        elif self.homeVillage.clanWar:
            if self.homeVillage.enterClanWar():
                self.clanWar.start()
            else:
                self.homeVillage.clanWar = False
        elif self.homeVillage.joinClanFlag and self.homeVillage.enterCapital:
            self.homeVillage.joinClan(self.capital_clan)
            self.homeVillage.joinClanFlag = False
            return None
        elif self.homeVillage.enterCapital:
            print(self.homeVillage.enterCapital)
            # 寻找都城
            self.homeVillage.tryToFindCapitalEntry()
            print("进入都城。。。")
            self.homeVillage.enterCapital = self.clanCapital.start()
            return True
        elif self.homeVillage.goBack:
            with open("cache/last_clan.txt", 'r') as f:
                tag = f.read()
            self.homeVillage.joinClan(tag, False)
            self.homeVillage.goBack = False
            return True
        elif self.homeVillage.attack:
            # 寻找对手进攻
            if self.homeVillage.searchOpponents():
                self.state = Enviroment.HOME_ATTACK
                print("进入进攻界面。。。")
                self.homeAttack.attack()
            self.homeVillage.attack = False
            return None
        if self.homeVillage.sellMagicItem:
            self.homeVillage.sellMagicItems()
            self.homeVillage.sellMagicItem = False
            return None
        elif self.switchAccount:
            accountNums = len(self.accountList)
            if self.current_player_idx + 1 < accountNums:
                if not self.homeVillage.switchAccount(self.accountList[self.current_player_idx + 1]):
                    return None
            else:
                self.homeVillage.switchAccount(self.accountList[0])
            self.homeVillage = HomeVillage(self.windowBounds, **self.home_village_flags)
            self.current_player_idx += 1
            if self.current_player_idx >= accountNums:
                self.current_player_idx = 0
            self.current_player_name = self.accountList[self.current_player_idx]
            return True
        return None

    def captureScreen(self):
        captureScreenRegion(self.windowBounds, self.screenShotPath)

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



