
import pyperclip

from Detections.DetectionTarget import findTargetSingle, isGrayscaleByConversion
from Detections.DetectionOCR import checkTextInRelativeRegion, findAllTextInRelativeRegion
from Utils.AutoOperations import *
from Utils.WindowTools import captureScreenRegion, cropImageByRelativeCoordinates, cropImageByCoordinatesFromImage
from Environments.BasicEnv import BasicEnv

import numpy as np
from enum import Enum

class MagicItems(Enum):
    RESOURCE_POTION = "resource_potion"
    CLOCK_TOWER_POTION = "clock_tower_potion"
    WALL_RING = "wall_ring"
    BUILDER_STAR_JAR = "builder_star_jar"

    def __str__(self):
        return self.value

class HomeVillage(BasicEnv):
    def __init__(self, screenRegion, enterCapital=True, attack=False, sellMagicItem=True, joinClanFlag=True,
                 goBack=False, clanWar=True):
        super().__init__(screenRegion)

        self.imgHomeAttackPath = (self.buttonDir / "home_attack_button.png").resolve()
        self.imgCapitalEntryPath = (self.buttonDir / "capital_entry.png").resolve()
        self.imgTownHallDir = (self.resDir / "home/townhall").resolve()
        self.imgMagicItemsDir = (self.resDir / "home/magicItems").resolve()

        self.homeSearchOpponentRegion = (0.681, 0.608, 0.76, 0.671)
        self.switchAccountRegion = (0.6262, 0.5204, 0.9037, 0.9938)

        self.enterCapital = enterCapital
        self.attack = attack
        self.sellMagicItem = sellMagicItem
        self.joinClanFlag = joinClanFlag
        self.goBack = goBack
        self.clanWar = clanWar

    def findCapitalEntryLoc(self, threshold=0.8):
        bestMatchDict = findTargetSingle(self.screenShotPath, self.imgCapitalEntryPath, threshold=threshold,
                                         scales=np.linspace(0.5, 2.0, 16))
        if bestMatchDict is not None:
            return bestMatchDict.get('center')
        return None

    def findHomeAttackButtonLoc(self):
        setting_img_path =  (self.buttonDir / "home_attack_button.png").resolve()
        bestMatchDict = findTargetSingle(self.screenShotPath, setting_img_path, threshold=0.9,
                                         scales=np.linspace(0.5, 1.5, 21))
        if bestMatchDict is not None:
            return bestMatchDict.get('center')
        return None

    def isHomeVillage(self):
        bestMatchDict = findTargetSingle(self.screenShotPath, self.imgHomeAttackPath, threshold=0.9,
                                         scales=np.linspace(0.5, 1.5, 21))
        if bestMatchDict is not None:
            return True
        return False

    def tryToFindCapitalEntry(self, trials=5):
        global loc
        for i in range(3):
            dragFromLeftDownToRightUp(self.screenRegion)
            sleepForRandomTime(1.0, 1.1)
            self.captureScreen()
            loc = self.findCapitalEntryLoc()
            if loc is not None:
                break
            sleepForRandomTime()
        if loc is None:
            dragFromRightToLeft(self.screenRegion, 0.2)
        if not loc is None:
            locMoved = getPosMoved(self.screenRegion, loc[0], loc[1])
            moveAndClick(*locMoved)
            return True
        return False

    def enterClanWar(self):
        self.captureScreen()
        template_path = (self.buttonDir / 'clan_war_chance_left.png')
        match = findTargetSingle(self.screenShotPath, template_path, threshold=0.975)
        print("Enter", match)
        if match is None:
            return False
        template_path = (self.buttonDir / 'clan_war.png')
        match = findTargetSingle(self.screenShotPath, template_path)
        if match is not None:
            loc = match.get('center')
            locMoved = getPosMoved(self.screenRegion, loc[0], loc[1])
            moveAndClick(*locMoved)
            print("进入部落战界面")
            return True
        return False

    def isSearchOpponentButtonIsExits(self):
        res, _ = checkTextInRelativeRegion(self.screenShotPath, self.homeSearchOpponentRegion, "对手")
        return res

    def searchOpponents(self, testRounds=5):
        self.captureScreen()
        homeAttackLoc = self.findHomeAttackButtonLoc()
        if homeAttackLoc is not None:
            locMoved = getPosMoved(self.screenRegion, homeAttackLoc[0], homeAttackLoc[1])
            moveAndClick(*locMoved)
            sleepForRandomTime(0.3, 0.5)
            self.captureScreen()
            xRatio, yRatio = getMidPoint(self.homeSearchOpponentRegion)
            x, y = getPosByRatio(self.screenRegion, xRatio, yRatio)
            moveAndClick(x, y)
            sleepForRandomTime(1.5, 2.0)
            self.captureScreen()
            # 持续进行检测是否进入进攻
            isAttackPage = False
            counter = 0
            while(isAttackPage == False):
                isAttackPage = self.isEndAttackButtonExists()
                counter += 1
                if counter >= testRounds:
                    return False
                sleepForRandomTime(1.5, 2.0)
                self.captureScreen()
            return True
        return False

    def findMagicItemEntry(self):
        global res
        self.captureScreen()
        for i in range(13, 14):
            templatePath = f"{self.imgTownHallDir}/th_{i}.png"
            res = findTargetSingle(self.screenShotPath, templatePath)
            if res is not None:
                break
        if res is None:
            return False
        loc = res.get('center')
        loc = getPosMoved(self.screenRegion, *loc)
        moveAndClick(*loc)
        # 进入魔法物品界面
        self.captureScreen()
        res2 = findTargetSingle(self.screenShotPath, f"{self.buttonDir}/magic_item_entry.png")
        if res2 is not None:
            loc = res2.get('center')
            loc = getPosMoved(self.screenRegion, *loc)
            moveAndClick(*loc, moveDurationBase=0.15)
        else:
            return False
        return True

    def sellMagicItems(self):
        if not self.findMagicItemEntry():
            dragFromRightDownToLeftUp(self.screenRegion, strength=0.25)
            if not self.findMagicItemEntry():
                return False
        print("寻找魔法物品并出售")
        # 寻找魔法物品并出售
        sleepForRandomTime(1.0, 1.5)
        self.captureScreen()
        allItemsToSell = [
            MagicItems.RESOURCE_POTION,
            MagicItems.CLOCK_TOWER_POTION,
            MagicItems.WALL_RING,
            MagicItems.BUILDER_STAR_JAR
        ]
        for item in allItemsToSell:
            flag = True
            while (flag):
                self.captureScreen()
                templatePath = f"{self.imgMagicItemsDir}/{item}.png"
                res = findTargetSingle(self.screenShotPath, templatePath, threshold=0.97)
                if res is not None:
                    image = cropImageByRelativeCoordinates(self.screenShotPath, (0.0, 0.0, 1.0, 1.0))
                    top, left = res.get('topLeft')
                    bottom, right = res.get('bottomRight')
                    image = cropImageByCoordinatesFromImage(image, (top, left, bottom, right))

                    if (isGrayscaleByConversion(image, threshold=0.9)):
                        print(f"魔法物品{item.value}不存在！")
                        flag = False
                        continue
                    else:
                        loc = res.get('center')
                        loc = getPosMoved(self.screenRegion, *loc)
                        moveAndClick(*loc)
                        # 进行出售
                        sleepForRandomTime(0.05, 0.1)
                        self.captureScreen()
                        templatePath = f"{self.buttonDir}/magic_item_sell.png"
                        res = findTargetSingle(self.screenShotPath, templatePath)
                        if res is not None:
                            loc = res.get('center')
                            loc = getPosMoved(self.screenRegion, *loc)
                            moveAndClick(*loc, moveDurationBase=0.1)
                        sleepForRandomTime(0.05, 0.06)
                        self.captureScreen()
                        templatePath = f"{self.buttonDir}/magic_item_sell_confirm.png"
                        res = findTargetSingle(self.screenShotPath, templatePath)
                        if res is not None:
                            loc = res.get('center')
                            loc = getPosMoved(self.screenRegion, *loc)
                            moveAndClick(*loc, moveDurationBase=0.1)
                            allItemsToSell.remove(item)
                            allItemsToSell.insert(0, item)
                            sleepForRandomTime(0.05, 0.08)
                            if random.random() < 0.2:
                                sleepForRandomTime(1.0, 2.0)
                else:
                    flag = False
        dragFromDownToUp(self.screenRegion, strength=0.05)
        for item in allItemsToSell:
            flag = True
            while (flag):
                self.captureScreen()
                templatePath = f"{self.imgMagicItemsDir}/{item}.png"
                res = findTargetSingle(self.screenShotPath, templatePath, threshold=0.97)
                if res is not None:
                    image = cropImageByRelativeCoordinates(self.screenShotPath, (0.0, 0.0, 1.0, 1.0))
                    top, left = res.get('topLeft')
                    bottom, right = res.get('bottomRight')
                    image = cropImageByCoordinatesFromImage(image, (top, left, bottom, right))

                    if (isGrayscaleByConversion(image, threshold=0.9)):
                        print(f"魔法物品{item.value}不存在！")
                        flag = False
                        continue
                    else:
                        loc = res.get('center')
                        loc = getPosMoved(self.screenRegion, *loc)
                        moveAndClick(*loc)
                        # 进行出售
                        sleepForRandomTime(0.2, 0.3)
                        self.captureScreen()
                        templatePath = f"{self.buttonDir}/magic_item_sell.png"
                        res = findTargetSingle(self.screenShotPath, templatePath)
                        if res is not None:
                            loc = res.get('center')
                            loc = getPosMoved(self.screenRegion, *loc)
                            moveAndClick(*loc, moveDurationBase=0.1)
                        sleepForRandomTime(0.1, 0.2)
                        self.captureScreen()
                        templatePath = f"{self.buttonDir}/magic_item_sell_confirm.png"
                        res = findTargetSingle(self.screenShotPath, templatePath)
                        if res is not None:
                            loc = res.get('center')
                            loc = getPosMoved(self.screenRegion, *loc)
                            moveAndClick(*loc, moveDurationBase=0.1)
                            allItemsToSell.remove(item)
                            allItemsToSell.insert(0, item)
                            sleepForRandomTime(0.1, 0.2)
                else:
                    flag = False
        templatePath = f"{self.buttonDir}/magic_items_X.png"
        res = findTargetSingle(self.screenShotPath, templatePath)
        if res is not None:
            loc = res.get('center')
            loc = getPosMoved(self.screenRegion, *loc)
            moveAndClick(*loc, moveDurationBase=0.1)
            sleepForRandomTime()
            self.captureScreen()
            for i in range(13, 14):
                templatePath = f"{self.imgTownHallDir}/th_{i}.png"
                res = findTargetSingle(self.screenShotPath, templatePath)
                if res is not None:
                    break
            if res is not None:
                loc = res.get('center')
                loc = getPosMoved(self.screenRegion, *loc)
                moveAndClick(*loc)
                return None
            return None
        return None

    def joinClan(self, clanTag, copy=True):
        # 点击个人经验位置进入主页
        pos = getPosMoved(self.screenRegion, 33, 66, False)
        moveAndClick(*pos)
        sleepForRandomTime(2.0, 2.1)
        # 检查数否进入主页
        self.captureScreen()
        templatePath = (self.buttonDir / "edit_tag.png")
        match = findTargetSingle(self.screenShotPath, templatePath)
        if match is None:
            return
        # 储存现在的部落
        if copy:
            pos = getPosMoved(self.screenRegion, 339, 75, False)
            moveAndClick(*pos)
            sleepForRandomTime()
            self.captureScreen()
            templatePath = (self.buttonDir / "share.png")
            match = findTargetSingle(self.screenShotPath, templatePath, threshold=0.95)
            if match is not None:
                pos = match.get('center')
                pos = getPosMoved(self.screenRegion, *pos)
                moveAndClick(*pos)
                sleepForRandomTime()
                pos = getPosMoved(self.screenRegion, 492, 169, False)
                moveAndClick(*pos)
                content = pyperclip.paste()
                if content == clanTag:
                    sleepForRandomTime()
                    pos = getPosMoved(self.screenRegion, 703, 72, False)
                    moveAndClick(*pos)
                    return
                print("当前部落：", content)
                savePath = (self.cacheDir / "last_clan.txt")
                with open(savePath, 'w') as fp:
                    fp.write(content)
        # 查找部落
        pos = getPosMoved(self.screenRegion, 474, 71, False)
        moveAndClick(*pos)
        sleepForRandomTime()
        pos = getPosMoved(self.screenRegion, 389, 129, False)
        moveAndClick(*pos)
        sleepForRandomTime()
        # 点击搜索框
        pos = getPosMoved(self.screenRegion, 170, 181, False)
        moveAndClick(*pos)
        sleepForRandomTime()
        # 输入标签
        pyperclip.copy(clanTag)
        pyautogui.hotkey('command', 'v')
        # 搜索
        pos = getPosMoved(self.screenRegion, 445, 186, False)
        moveAndClick(*pos)
        sleepForRandomTime(1.5, 2.0)
        pos = getPosMoved(self.screenRegion, 428, 256, False)
        moveAndClick(*pos)
        sleepForRandomTime(1.5, 2.0)
        pos = getPosMoved(self.screenRegion, 638, 339, False)
        moveAndClick(*pos)
        sleepForRandomTime(1.5, 2.0)
        pos = getPosMoved(self.screenRegion, 460, 324, False)
        moveAndClick(*pos, clickOffset=10)

    def switchAccount(self, name):
        # 进入切号界面
        self.captureScreen()
        templatePath = (self.buttonDir / "settings.png").resolve()
        match = findTargetSingle(self.screenShotPath, templatePath)
        if match is None:
            return False
        pos = match.get('center')
        pos = getPosMoved(self.screenRegion, *pos)
        moveAndClick(*pos)
        sleepForRandomTime(1.0, 1.1)
        self.captureScreen()
        templatePath = (self.buttonDir / "switch_account.png").resolve()
        match = findTargetSingle(self.screenShotPath, templatePath)
        if match is None:
            return False
        pos = match.get('center')
        pos = getPosMoved(self.screenRegion, *pos)
        moveAndClick(*pos)
        sleepForRandomTime(2.0, 2.1)
        # 寻找
        moveBeginPos = (634, 373)
        flag = True
        lastLoginPos = (-1, -1)
        while(flag):
            sleepForRandomTime()
            self.captureScreen()
            res = findAllTextInRelativeRegion(self.screenShotPath, self.switchAccountRegion, lang='chi_sim', minConfidence=50)
            if len(res) > 0:
                for dic in res:
                    print(dic)
                    if name in dic['text']:
                        print(f"切换账号到{name}")
                        loc = (dic['original_center_x'], dic['original_center_y'])
                        loc = getPosMoved(self.screenRegion, *loc)
                        moveAndClick(*loc, moveDurationBase=0.2)
                        flag = False
                        break
                    if "登" in dic['text']:
                        posLogin = (dic['original_center_x'], dic['original_center_y'])
                        if posLogin[1] - lastLoginPos[1] < 3:
                            flag = False
                            break
                        else:
                            lastLoginPos = posLogin

            # 往下翻动
            moveBeginX, moveBeginY = getPosMoved(self.screenRegion, *moveBeginPos, half=False)
            randomXOffset = random.randint(0, 50)
            randomYOffset = random.randint(0, 40)
            dragXOffset = random.randint(30, 50)
            dragYOffset = random.randint(50, 70)
            moveTo(moveBeginX + randomXOffset, moveBeginY + randomYOffset)
            sleepForRandomTime()
            dragTo(moveBeginX + randomXOffset + dragXOffset, moveBeginY + randomYOffset - dragYOffset)
        return True


if __name__ == '__main__':
    from Utils.WindowTools import activateApp, getWindowInfo
    app = 'MuMu安卓设备'
    window = getWindowInfo(app)[0]
    bounds : dict = window.get('bounds')
    windowRegion = (bounds.get('X'), bounds.get('Y'), bounds.get('Width'), bounds.get('Height'))
    activateApp(app)

    home = HomeVillage(windowRegion)
    # home.tryToFindCapitalEntry()
    # print(loc)
    # home.sellMagicItems()
    # home.switchAccount('a19')
    # home.joinClanFlag("#2RRCUVQQ9")
    home.enterClanWar()
